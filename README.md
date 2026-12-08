# Ticket Booking Management System

## Project Description
A menu-driven Ticket Booking Management System developed using C programming. It uses Arrays, Stack, and Circular Queue to manage ticket bookings, cancellations, waiting lists, and booking history.

## Features
1. **Book Ticket** – Book tickets with automatic seat allocation and unique ticket IDs.
2. **Add to Waiting List** – Add passengers to a FIFO waiting list.
3. **Display Waiting List** – View passengers and their queue positions.
4. **Cancel Ticket** – Cancel bookings and automatically promote waiting-list passengers.
5. **Restore Cancelled Ticket** – Restore previously cancelled tickets.
6. **View Available Seats** – Check total, confirmed, and available seats.
7. **Search Ticket** – Find confirmed tickets using ticket IDs.
8. **Booking History** – View records of all booking-related operations.
9. **Exit** – Close the application.

## Data Structures Used
- **Arrays:** Store ticket details, passenger records, seat status, and booking history.
- **Circular Queue:** Manage the waiting list using FIFO (First In, First Out).
- **Stack:** Store cancelled tickets using LIFO (Last In, First Out).

## System Specifications
| Parameter | Details |
|---|---|
| Language | C |
| Compiler | GCC |
| Total Seats | 20 |
| Waiting List Capacity | 15 |
| Booking History | 500 records |
| Initial Ticket ID | 1001 |

## How to Run

**1. Clone the repository**
```bash
git clone https://github.com/USERNAME/Ticket-Management-System.git
```

**2. Open the project folder**
```bash
cd Ticket-Management-System
```

**3. Compile the program**
```bash
gcc ticketsystem.c -o ticket_system
```

**4. Run the program**
```bash
./ticket_system
```

## Key Highlights
- Automatic seat allocation.
- Unique ticket ID generation.
- FIFO-based waiting-list management.
- Automatic passenger promotion after cancellation.
- Ticket restoration and search.
- Booking history maintenance.

## Limitations
- Supports a maximum of 20 seats and 15 waiting-list passengers.
- Data is stored temporarily in arrays and is lost when the program exits.
- No database or permanent file storage.

## Conclusion
This project demonstrates the practical implementation of Arrays, Stack, and Circular Queue in C through a simple ticket booking and management application.
