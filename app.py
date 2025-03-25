from flask import Flask, render_template, request, redirect, url_for, send_file, flash, session
from flask_sqlalchemy import SQLAlchemy
from apscheduler.schedulers.background import BackgroundScheduler
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash, check_password_hash
import pandas as pd
import os
import smtplib
import random
from email.mime.text import MIMEText

app = Flask(__name__)
app.secret_key = 'your_secret_key' 
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///seatx.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
scheduler = BackgroundScheduler()
scheduler.start()

# Models

class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)

class Classroom(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    block = db.Column(db.String(50), nullable=False)
    capacity = db.Column(db.Integer, nullable=False)

class Student(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    roll_number = db.Column(db.String(50), nullable=False)
    name = db.Column(db.String(100), nullable=True)
    email = db.Column(db.String(100), nullable=False)
    student_class = db.Column(db.String(50), nullable=True)
    department = db.Column(db.String(100), nullable=True)
    semester = db.Column(db.String(50), nullable=True)

class SeatingPlan(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    classroom = db.Column(db.String(100), nullable=False)
    seat = db.Column(db.String(50), nullable=False)
    roll_number = db.Column(db.String(50), nullable=False)
    name = db.Column(db.String(100), nullable=False)

class ExamConfig(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    exam_time = db.Column(db.String(100), nullable=False)

@app.route('/')
def index():
    return render_template('main_page.html')

@app.route('/home')
def home():
    return render_template('home.html')  

@app.route('/dashboard')
def dashboard():
    return render_template('dashboard.html') 

@app.route('/dashboardinv')
def dashboard_inv():
    return render_template('dashboardinv.html')  

@app.route('/emergency')
def emergency():
    return render_template('emergency.html')

@app.route('/credit')
def credit():
    return render_template('credit.html')


@app.route('/sign_up', methods=['GET', 'POST'])
def sign_up():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password']
        
        print(f"Received: username={username}, email={email}, password={password}")

        if not username.isalnum():
            flash("Username can only contain letters and numbers.", "error")
            return redirect(url_for('sign_up'))

        if User.query.filter_by(email=email).first() or User.query.filter_by(username=username).first():
            print("Error: User already exists")
            flash("Account with this email or username already exists.", "error")
            return redirect(url_for('sign_up'))

        hashed_password = generate_password_hash(password, method='pbkdf2:sha256')
        print(f"Hashed password: {hashed_password}")

        new_user = User(username=username, email=email, password=hashed_password)
        db.session.add(new_user)
        db.session.commit()
        print("User created successfully")
        flash("Sign up successful. Please log in.", "success")
        return redirect(url_for('login'))

    return render_template('sign_up.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        # Check if user exists in the database
        user = User.query.filter_by(username=username).first()

        if user:
            # Check if password matches
            if check_password_hash(user.password, password):
                session['user_id'] = user.id
                session['username'] = user.username
                flash(f"Welcome back, {user.username}!", "success")
                return redirect(url_for('home'))
            else:
                flash("Incorrect password. Please try again.", "error")
        else:
            flash("Username not found. Please sign up first.", "error")

        return redirect(url_for('login'))

    return render_template('login.html')



@app.route('/upload', methods=['POST'])
def upload():
    exam_time = request.form.get('exam_time')

    if not exam_time:
        return "Error: Examination time not provided.", 400

    db.session.query(ExamConfig).delete()
    db.session.add(ExamConfig(exam_time=exam_time))

    if 'classrooms' in request.files and 'students' in request.files:
        classrooms_file = request.files['classrooms']
        students_file = request.files['students']

        upload_dir = os.path.join('uploads')
        os.makedirs(upload_dir, exist_ok=True)

        classrooms_path = os.path.join(upload_dir, 'classrooms.xlsx')
        students_path = os.path.join(upload_dir, 'students.xlsx')

        classrooms_file.save(classrooms_path)
        students_file.save(students_path)

        db.session.query(Student).delete()
        db.session.query(Classroom).delete()
        db.session.query(SeatingPlan).delete()
        db.session.commit()

        classrooms_df = pd.read_excel(classrooms_path)
        for _, row in classrooms_df.iterrows():
            classroom = Classroom(name=row['Classroom'], block=row['Block'], capacity=row['Capacity'])
            db.session.add(classroom)

        students_df = pd.read_excel(students_path)
        students_df = students_df.dropna(subset=['Roll Number', 'Name', 'Email', 'Class', 'Department', 'Semester'])
        for _, row in students_df.iterrows():
            student = Student(
                roll_number=row['Roll Number'],
                name=row['Name'],
                email=row['Email'],
                student_class=row['Class'],
                department=row['Department'],
                semester=row['Semester']
            )
            db.session.add(student)

        db.session.commit()
        return redirect(url_for('dashboard'))

    return "Error: Files not uploaded. Please try again."

def is_adjacent_violation(grid, row, col, student, relaxed=False):
    """Check adjacency constraints for seating."""
    adjacent_positions = [
        (row - 1, col),  # Above
        (row + 1, col),  # Below
        (row, col - 1),  # Left
        (row, col + 1)   # Right
    ]

    for adj_row, adj_col in adjacent_positions:
        if 0 <= adj_row < len(grid) and 0 <= adj_col < len(grid[0]):  # Ensure valid position
            adjacent_student = grid[adj_row][adj_col]
            if adjacent_student and adjacent_student.department == student.department and adjacent_student.semester == student.semester:
                if not relaxed:  # Strict mode
                    return True
                elif adj_row == row:  # Ignore vertical adjacency in relaxed mode
                    continue
                elif adj_col == col:  # Ignore horizontal adjacency in relaxed mode
                    continue

    return False


def backtrack_seating(grid, students, index, relaxed=False):
    """Recursive backtracking function for seating students."""
    if index >= len(students):  # Base case: All students are seated
        return True

    student = students[index]

    for row in range(len(grid)):
        for col in range(len(grid[0])):
            if grid[row][col] is None and not is_adjacent_violation(grid, row, col, student, relaxed):
                # Place the student
                grid[row][col] = student

                # Recurse to seat the next student
                if backtrack_seating(grid, students, index + 1, relaxed):
                    return True  # Found a valid arrangement

                # Undo the placement (backtrack)
                grid[row][col] = None

    return False  # No valid configuration found


@app.route('/generate_seating', methods=['POST'])
def generate_seating():
    classrooms = Classroom.query.all()
    students = Student.query.all()

    # Validate and shuffle students
    if not students:
        return "Error: No students available for seating.", 400

    random.shuffle(students)  # Randomize student order

    total_seats = sum([c.capacity for c in classrooms])
    if len(students) > total_seats:
        return f"Error: Not enough total seats available! {len(students)} students and only {total_seats} seats."

    seating_plan = []
    seat_columns = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H', 'I']

    # Create a grid for all classrooms
    grid = []
    classroom_map = {}
    for classroom in classrooms:
        rows = (classroom.capacity + len(seat_columns) - 1) // len(seat_columns)
        classroom_map[classroom.name] = len(grid)
        grid.extend([[None for _ in range(len(seat_columns))] for _ in range(rows)])

    # Attempt to seat all students with strict constraints
    if not backtrack_seating(grid, list(students), 0, relaxed=False):
        # Relax constraints if strict seating fails
        print("Relaxing constraints to find a valid seating arrangement...")
        if not backtrack_seating(grid, list(students), 0, relaxed=True):
            return "Error: No valid seating arrangement found even after relaxing constraints."

    # Convert the grid to a seating plan
    student_index = 0
    for classroom in classrooms:
        start_row = classroom_map[classroom.name]
        for row in range(start_row, start_row + classroom.capacity // len(seat_columns)):
            for col in range(len(seat_columns)):
                if grid[row][col]:
                    student = grid[row][col]
                    seat_label = f"{seat_columns[col]}{row + 1}"
                    seating_plan.append({
                        'classroom': classroom.name,
                        'block': classroom.block,
                        'seat': seat_label,
                        'roll_number': student.roll_number,
                        'name': student.name
                    })
                    db.session.add(SeatingPlan(
                        classroom=classroom.name,
                        seat=seat_label,
                        roll_number=student.roll_number,
                        name=student.name
                    ))

    db.session.commit()
    return render_template('seating_plan.html', seating=seating_plan)

def send_email_notifications():
    with app.app_context():
        exam_config = ExamConfig.query.first()
        if not exam_config or not exam_config.exam_time:
            print("Error: Examination time not set.")
            return

        students = Student.query.all()
        seating_plan = {sp.roll_number: sp for sp in SeatingPlan.query.all()}

        sender_email = "seatx.app@gmail.com"
        sender_password = "vugo bnrz eueb fakr"

        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(sender_email, sender_password)

            for student in students:
                if student.roll_number in seating_plan:
                    seating = seating_plan[student.roll_number]
                    message = f"""
                    Dear {student.name},

                    Your seating for the exam is:

                    Classroom: {seating.classroom}
                    Seat: {seating.seat}

                    Kindly attend your examination on time.
                    """
                    msg = MIMEText(message)
                    msg['Subject'] = "Exam Seating Details"
                    msg['From'] = sender_email
                    msg['To'] = student.email

                    server.sendmail(sender_email, student.email, msg.as_string())

@app.route('/send_notifications', methods=['POST'])
def schedule_notifications():
    exam_config = ExamConfig.query.first()
    if not exam_config or not exam_config.exam_time:
        return "Error: Examination time not set.", 400

    exam_time = datetime.strptime(exam_config.exam_time, "%Y-%m-%dT%H:%M")
    notify_time = exam_time - timedelta(minutes=15)

    scheduler.add_job(func=send_email_notifications, trigger='date', run_date=notify_time)

    return f"Notifications have been scheduled for {notify_time.strftime('%Y-%m-%d %H:%M')}"

@app.route('/upload_students', methods=['POST'])
def upload_students():
    if 'students_file' not in request.files:
        return "Error: No file uploaded.", 400

    file = request.files['students_file']
    if file.filename == '':
        return "Error: Empty file name.", 400

    if not (file.filename.endswith('.xlsx') or file.filename.endswith('.csv')):
        return "Error: Unsupported file format. Please upload a .xlsx or .csv file.", 400

    try:
        if file.filename.endswith('.xlsx'):
            data = pd.read_excel(file)
        else:
            data = pd.read_csv(file)

        if 'Roll Number' not in data.columns or 'Email' not in data.columns:
            return "Error: Required columns ('Roll Number' and 'Email') are missing in the file.", 400

        db.session.query(Student).delete()

        for _, row in data.iterrows():
            if pd.isna(row['Roll Number']) or pd.isna(row['Email']):
                continue

            student = Student(
                roll_number=row['Roll Number'],
                email=row['Email'],
                name='',
                student_class='',
                department='',
                semester=''
            )
            db.session.add(student)

        db.session.commit()
        return render_template('emergency.html', upload_success="Student data uploaded successfully!")

    except Exception as e:
        return render_template('emergency.html', upload_error=f"Error processing the file: {str(e)}")


@app.route('/upload_emergency_data', methods=['POST'])
def upload_emergency_data():
    recipient = request.form.get('recipient')
    student_file = request.files.get('students_file')
    faculty_file = request.files.get('faculty_file')

    # Clear old uploaded files
    os.makedirs('uploads/emergency', exist_ok=True)
    for file in ['students.xlsx', 'faculty.xlsx']:
        file_path = os.path.join('uploads/emergency', file)
        if os.path.exists(file_path):
            os.remove(file_path)

    student_saved = False
    faculty_saved = False

    # Handle Student file upload
    if recipient in ["Students", "Both"] and student_file:
        student_path = os.path.join('uploads/emergency', 'students.xlsx')
        student_file.save(student_path)
        student_saved = True

    # Handle Faculty file upload
    if recipient in ["Faculties", "Both"] and faculty_file:
        faculty_path = os.path.join('uploads/emergency', 'faculty.xlsx')
        faculty_file.save(faculty_path)
        faculty_saved = True

    flash("Data uploaded successfully!", "success")
    return redirect(url_for('emergency'))



@app.route('/send_emergency_notification', methods=['POST'])
def send_emergency_notification():
    message = request.form.get('message')

    if not message:
        flash("Error: Message content is empty.", "error")
        return redirect(url_for('emergency'))

    email_body = f"This is an emergency notification: \n\n{message}"
    recipients = []

    # Paths for uploaded files
    students_path = "uploads/emergency/students.xlsx"
    faculty_path = "uploads/emergency/faculty.xlsx"

    # Process Students file if it exists
    if os.path.exists(students_path):
        students_df = pd.read_excel(students_path)
        if "Email" in students_df.columns:
            recipients.extend(students_df["Email"].dropna().tolist())

    # Process Faculty file if it exists
    if os.path.exists(faculty_path):
        faculty_df = pd.read_excel(faculty_path)
        if "Email" in faculty_df.columns:
            recipients.extend(faculty_df["Email"].dropna().tolist())

    if not recipients:
        flash("Error: No recipients found in the uploaded files!", "error")
        return redirect(url_for('emergency'))

   
    sender_email = "seatx.app@gmail.com"
    sender_password = "vugo bnrz eueb fakr"  

    try:
        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(sender_email, sender_password)

            for email in recipients:
                msg = MIMEText(email_body)
                msg["Subject"] = "Emergency Notification"
                msg["From"] = sender_email
                msg["To"] = email
                server.sendmail(sender_email, email, msg.as_string())

        flash("Emergency notifications sent successfully!", "success")

    except smtplib.SMTPException as e:
        flash(f"Error sending notifications: {str(e)}", "error")

    return redirect(url_for('emergency'))


@app.route('/download', methods=['GET'])
def download():
    seating_data = SeatingPlan.query.all()

    data = [{
        'Classroom': seat.classroom,
        'Seat': seat.seat,
        'Roll Number': seat.roll_number,
        'Name': seat.name
    } for seat in seating_data]
    df = pd.DataFrame(data)

    output_file = os.path.join('downloads', 'seating_plan.xlsx')
    os.makedirs('downloads', exist_ok=True)
    df.to_excel(output_file, index=False)

    if not os.path.exists(output_file):
        return "Error: File not found. Please try again.", 404

    return send_file(output_file, as_attachment=True, download_name='seating_plan.xlsx')

class InvigilationPlan(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    professor_name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), nullable=False)
    classroom_name = db.Column(db.String(100), nullable=False)

def assign_invigilators():
    professors = pd.read_excel('uploads/faculty.xlsx')
    classrooms = pd.read_excel('uploads/classrooms.xlsx')
    
    professor_list = professors.to_dict('records')
    classroom_list = classrooms.to_dict('records')
    random.shuffle(professor_list)
    
    assignments = []
    pending_professors = []
    assigned_rooms = {}
    
    for room in sorted(classroom_list, key=lambda x: -x['Capacity']):
        assigned_rooms[room['Classroom']] = []
    
    for prof in professor_list:
        assigned = False
        for room in assigned_rooms:
            if len(assigned_rooms[room]) < 2 and all(p['Department'] != prof['Department'] for p in assigned_rooms[room]):
                assigned_rooms[room].append(prof)
                assignments.append((prof['Name'], prof['Email'], room))
                assigned = True
                break
        if not assigned:
            pending_professors.append(prof)
    
    for room in sorted(assigned_rooms.keys(), key=lambda x: -classrooms[classrooms['Classroom'] == x]['Capacity'].values[0]):
        while len(assigned_rooms[room]) < 2 and pending_professors:
            prof = pending_professors.pop(0)
            assigned_rooms[room].append(prof)
            assignments.append((prof['Name'], prof['Email'], room))
    
    db.session.query(InvigilationPlan).delete()
    for name, email, classroom in assignments:
        db.session.add(InvigilationPlan(professor_name=name, email=email, classroom_name=classroom))
    db.session.commit()
    
    return assignments, pending_professors

@app.route('/upload_invigilation', methods=['POST'])
def upload_invigilation():
    if 'classrooms' not in request.files or 'professors' not in request.files:
        flash("Error: Required files not uploaded.", "error")
        return redirect(url_for('dashboard_inv'))
    
    classrooms_file = request.files['classrooms']
    professors_file = request.files['professors']
    exam_time = request.form.get('exam_time')

    if not exam_time:
        flash("Error: Examination time is required.", "error")
        return redirect(url_for('dashboard_inv'))

    os.makedirs('uploads', exist_ok=True)
    classrooms_path = os.path.join('uploads', 'classrooms.xlsx')
    professors_path = os.path.join('uploads', 'faculty.xlsx')

    classrooms_file.save(classrooms_path)
    professors_file.save(professors_path)
    
    db.session.query(ExamConfig).delete()
    db.session.add(ExamConfig(exam_time=exam_time))
    db.session.commit()
    
    flash("Data uploaded successfully!", "success")
    return redirect(url_for('dashboard_inv'))

@app.route('/generate_invigilation', methods=['POST'])
def generate_invigilation():
    assignments, unassigned_professors = assign_invigilators()
    if unassigned_professors:
        flash("Some professors could not be assigned due to constraints.", "warning")
    else:
        flash("Invigilation plan generated successfully!", "success")
    return redirect(url_for('view_invigilation'))

@app.route('/view_invigilation')
def view_invigilation():
    assignments = InvigilationPlan.query.all()
    return render_template('invigilation_plan.html', assignments=assignments)

def send_professor_email_notifications():
    with app.app_context():
        exam_config = ExamConfig.query.first()
        if not exam_config or not exam_config.exam_time:
            flash("Error: Examination time not set.", "error")
            return

        assignments = InvigilationPlan.query.all()
        sender_email = "seatx.app@gmail.com"
        sender_password = "vugo bnrz eueb fakr"  # Use environment variable instead!

        with smtplib.SMTP('smtp.gmail.com', 587) as server:
            server.starttls()
            server.login(sender_email, sender_password)

            for entry in assignments:
                message = f"""
                Dear {entry.professor_name},

                You have been assigned to invigilate the examination in:
                Classroom: {entry.classroom_name}

                Please report at the scheduled examination time.

                Regards,
                SeatX Team
                """
                msg = MIMEText(message)
                msg['Subject'] = "Exam Invigilation Assignment"
                msg['From'] = sender_email
                msg['To'] = entry.email

                server.sendmail(sender_email, entry.email, msg.as_string())

        flash("Notifications sent successfully", "success")

@app.route('/send_professor_notifications', methods=['POST'])
def schedule_professor_notifications():
    exam_config = ExamConfig.query.first()
    if not exam_config or not exam_config.exam_time:
        flash("Error: Examination time not set.", "error")
        return redirect(url_for('view_invigilation'))

    exam_time = datetime.strptime(exam_config.exam_time, "%Y-%m-%dT%H:%M")
    notify_time = exam_time - timedelta(hours=1)  # 1 hour before exam

    if notify_time > datetime.now():
        scheduler.add_job(func=send_professor_email_notifications, trigger='date', run_date=notify_time)
        flash(f"Notifications scheduled for {notify_time.strftime('%Y-%m-%d %H:%M')}", "success")
    else:
        flash("Exam time has already passed or is too close to schedule notifications.", "error")
    
    return redirect(url_for('view_invigilation'))


@app.route('/download_invigilation', methods=['GET'])
def download_invigilation():
    assignments = InvigilationPlan.query.all()
    data = [{
        'Professor Name': entry.professor_name,
        'Email': entry.email,
        'Classroom': entry.classroom_name
    } for entry in assignments]
    df = pd.DataFrame(data)

    output_file = os.path.join('downloads', 'invigilation_plan.xlsx')
    os.makedirs('downloads', exist_ok=True)
    df.to_excel(output_file, index=False)

    return send_file(output_file, as_attachment=True, download_name='invigilation_plan.xlsx')



if __name__ == '__main__':
    with app.app_context():
        db.create_all()
    app.run(debug=True)

