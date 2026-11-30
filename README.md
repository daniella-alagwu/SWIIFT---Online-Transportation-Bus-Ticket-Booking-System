# SWIIFT — Online Transportation & Bus Ticket Booking System

A web-based bus ticket booking and schedule management platform developed for **BASCODETECH** using **Python, Django, MySQL, and Tailwind CSS**. The system digitizes route lookup, real-time seat availability, online reservations, ticket cancellations, and administrative fleet and booking oversight.

## Core Capabilities
- **Role-Based Access Control (RBAC):** Separate workflows and permissions for **Passengers** and **Administrators** (BASCODETECH staff).
- **Support Admin Provisioning:** Superadmins can create support-admin accounts; support admins must verify their email before accessing the dashboard.
- **Route, Bus & Schedule Management:** Admins configure active routes, register buses and seat capacities, set departure dates, times, and fares, and track remaining seats.
- **Trip Search & Seat Booking:** Passengers search by origin, destination, and travel date, view matching schedules and seat availability, book tickets with unique booking references, and prevent overbooking.
- **Booking History & Cancellations:** Passengers review past and upcoming trips and cancel eligible reservations before the defined cut-off time to release seats back into availability.
- **Admin Dashboard & Reporting:** Summarizes total bookings, today's departures, active routes and buses, revenue from confirmed bookings, and date-filtered booking reports.

## Tech Stack
- **Backend:** Python 3, Django
- **Database:** MySQL (`mysqlclient`)
- **Frontend:** Django Templates, Tailwind CSS v4 (`@tailwindcss/cli`), Playfair Display typography

## Project Structure
```text
swiift-booking-system/
├── config/          # Django project settings, URLs, and root views
├── accounts/        # Authentication and role-based access control (Passenger / Admin)
├── transport/       # Routes, buses, and trip schedules
├── bookings/        # Seat reservations, ticket references, and cancellations
├── dashboard/       # Admin oversight, metrics, and booking reports
├── templates/       # Base and page HTML templates
├── theme/src/       # Tailwind CSS input stylesheet
├── static/          # Compiled CSS and static assets
└── manage.py
```

## Local Setup Guide

### 1. Clone the Repository
```bash
git clone https://github.com/daniella-alagwu/SWIIFT---Online-Transportation-Bus-Ticket-Booking-System
cd swiift-booking-system
```

### 2. Create and Activate a Virtual Environment
**Windows (Command Prompt / PowerShell):**
```bash
python -m venv venv
venv\Scripts\activate
```

**macOS / Linux:**
```bash
python3 -m venv venv
source venv/bin/activate
```

### 3. Install Python Dependencies
```bash
pip install django mysqlclient python-dotenv
```

### 4. Create the MySQL Database
Log in to your MySQL server and create the database:
```sql
CREATE DATABASE swiift_db;
```

### 5. Configure Environment Variables
Create a `.env` file in the project root and add your local credentials:


### 6. Build Tailwind CSS
Install Node dependencies and compile the stylesheet:
```bash
npm install
npm run build:css
```

### 7. Apply Database Migrations and Run the Server
```bash
python manage.py check
python manage.py migrate
python manage.py runserver
```

Open `[http://127.0.0.1:8000/](http://127.0.0.1:8000/)` in your browser.