import os
from datetime import datetime
from flask import Flask, render_template, redirect, url_for, flash, request
from flask_sqlalchemy import SQLAlchemy
from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, FloatField, SelectField, SubmitField
from wtforms.validators import DataRequired, Length, EqualTo, NumberRange, ValidationError
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import (
    LoginManager,
    UserMixin,
    login_user,
    login_required,
    logout_user,
    current_user,
)

app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "pi3-iot-secret-key-2026")
basedir = os.path.abspath(os.path.dirname(__file__))
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(basedir, "iot_telemetry.db")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = "login"
login_manager.login_message_category = "warning"


# --------------------
# Database Models
# --------------------
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    readings = db.relationship("SensorReading", backref="operator", lazy=True)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)


class SensorReading(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    node_name = db.Column(db.String(64), nullable=False)
    sensor_type = db.Column(db.String(32), nullable=False)
    value = db.Column(db.Float, nullable=False)
    unit = db.Column(db.String(16), nullable=False)
    actuator_state = db.Column(db.String(16), default="OFF", nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"), nullable=False)


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


# --------------------
# Web Forms (Flask-WTF)
# --------------------
class RegistrationForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(min=3, max=64)])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=4)])
    confirm_password = PasswordField(
        "Confirm Password", validators=[DataRequired(), EqualTo("password")]
    )
    submit = SubmitField("Register")

    def validate_username(self, username):
        user = User.query.filter_by(username=username.data).first()
        if user:
            raise ValidationError("Username already exists. Choose a different one.")


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired()])
    password = PasswordField("Password", validators=[DataRequired()])
    submit = SubmitField("Log In")


class TelemetryForm(FlaskForm):
    node_name = StringField(
        "Pi / Node Name",
        default="RaspberryPi3-Node01",
        validators=[DataRequired(), Length(max=64)],
    )
    sensor_type = SelectField(
        "Sensor Type",
        choices=[
            ("Temperature", "Temperature (°C)"),
            ("Humidity", "Humidity (%)"),
            ("Soil Moisture", "Soil Moisture (%)"),
            ("Light Level", "Light Level (lux)"),
        ],
        validators=[DataRequired()],
    )
    value = FloatField(
        "Reading Value",
        validators=[DataRequired(), NumberRange(min=-100, max=100000)],
    )
    actuator_state = SelectField(
        "Relay / GPIO State",
        choices=[("OFF", "OFF"), ("ON", "ON")],
        validators=[DataRequired()],
    )
    submit = SubmitField("Log Telemetry")


# --------------------
# Routes
# --------------------
UNIT_MAP = {
    "Temperature": "°C",
    "Humidity": "%",
    "Soil Moisture": "%",
    "Light Level": "lux",
}


@app.route("/")
def index():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    form = RegistrationForm()
    if form.validate_on_submit():
        user = User(username=form.username.data)
        user.set_password(form.password.data)
        db.session.add(user)
        db.session.commit()
        flash("Account created! You can now log in.", "success")
        return redirect(url_for("login"))
    return render_template("register.html", form=form)


@app.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard"))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data).first()
        if user and user.check_password(form.password.data):
            login_user(user)
            flash(f"Welcome back, {user.username}!", "success")
            next_page = request.args.get("next")
            return redirect(next_page or url_for("dashboard"))
        flash("Invalid username or password.", "danger")
    return render_template("login.html", form=form)


@app.route("/logout")
@login_required
def logout():
    logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("login"))


@app.route("/dashboard", methods=["GET", "POST"])
@login_required
def dashboard():
    form = TelemetryForm()
    if form.validate_on_submit():
        unit = UNIT_MAP.get(form.sensor_type.data, "")
        reading = SensorReading(
            node_name=form.node_name.data,
            sensor_type=form.sensor_type.data,
            value=form.value.data,
            unit=unit,
            actuator_state=form.actuator_state.data,
            user_id=current_user.id,
        )
        db.session.add(reading)
        db.session.commit()
        flash("Sensor reading saved to SQLite database.", "success")
        return redirect(url_for("dashboard"))

    readings = (
        SensorReading.query.filter_by(user_id=current_user.id)
        .order_by(SensorReading.timestamp.desc())
        .all()
    )
    return render_template("dashboard.html", form=form, readings=readings)


@app.route("/toggle/<int:reading_id>", methods=["POST"])
@login_required
def toggle_actuator(reading_id):
    reading = SensorReading.query.get_or_404(reading_id)
    if reading.user_id != current_user.id:
        flash("Unauthorized action.", "danger")
        return redirect(url_for("dashboard"))
    reading.actuator_state = "OFF" if reading.actuator_state == "ON" else "ON"
    db.session.commit()
    flash(f"Toggled relay state for {reading.node_name} to {reading.actuator_state}.", "info")
    return redirect(url_for("dashboard"))


@app.route("/delete/<int:reading_id>", methods=["POST"])
@login_required
def delete_reading(reading_id):
    reading = SensorReading.query.get_or_404(reading_id)
    if reading.user_id != current_user.id:
        flash("Unauthorized action.", "danger")
        return redirect(url_for("dashboard"))
    db.session.delete(reading)
    db.session.commit()
    flash("Reading deleted.", "warning")
    return redirect(url_for("dashboard"))


if __name__ == "__main__":
    with app.app_context():
        db.create_all()
    # host="0.0.0.0" allows accessing the Pi 3 web server from your laptop browser
    app.run(host="0.0.0.0", port=5000, debug=True)