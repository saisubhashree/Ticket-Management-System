/*
 * Ticket Booking Management System
 * ---------------------------------
 * A menu-driven C program using arrays, a FIFO queue and a stack.
 *
 * Menu:
 *   1. Book Ticket
 *   2. Add to Waiting List
 *   3. Display Waiting List
 *   4. Cancel Ticket
 *   5. Restore Cancelled Ticket
 *   6. View Available Seats
 *   7. Search Ticket
 *   8. Display Booking History
 *   9. Exit
 *
 * Assumptions:
 *   - 20 seats, numbered 1 to 20; seats are assigned automatically
 *   - The waiting list is a FIFO queue that holds up to 15 passengers
 *   - Ticket IDs start at 1001 and increase by 1 for every booking
 *   - Cancelled tickets are kept on a stack so they can be restored
 *   - When a ticket is cancelled, the first waiting-list passenger is
 *     promoted automatically into the freed seat
 *   - The booking history keeps the latest 500 operations
 */

#include <stdio.h>
#include <string.h>

#define MAX_SEATS    20
#define MAX_WAITLIST 15
#define MAX_HISTORY  500
#define NAME_LEN     50
#define ACTION_LEN   20
#define EXIT_CHOICE  9

#define STATUS_CANCELLED 0
#define STATUS_CONFIRMED 1

/* Details of one ticket. */
typedef struct {
    int  ticketId;
    char name[NAME_LEN];
    int  age;
    int  seatNo;
    int  status;          /* STATUS_CONFIRMED or STATUS_CANCELLED */
} Ticket;

/* One entry in the booking history. */
typedef struct {
    int  ticketId;
    char name[NAME_LEN];
    int  seatNo;
    char action[ACTION_LEN];
} HistoryEntry;

/* A passenger waiting for a seat. */
typedef struct {
    char name[NAME_LEN];
    int  age;
} WaitlistPassenger;

/* Confirmed tickets. */
Ticket confirmedTickets[MAX_SEATS];
int    confirmedCount = 0;
int    availableSeats = MAX_SEATS;

/* Stack of cancelled tickets (most recent cancellation on top). */
Ticket cancelledStack[MAX_SEATS];
int    cancelledTop = -1;

/* seatOccupied[0] is unused; valid seats are 1..MAX_SEATS. */
int seatOccupied[MAX_SEATS + 1] = {0};

/* Booking history. */
HistoryEntry history[MAX_HISTORY];
int          historyCount = 0;

/* Circular queue for the waiting list. */
WaitlistPassenger waitlist[MAX_WAITLIST];
int               waitlistFront = 0;
int               waitlistRear = -1;
int               waitlistCount = 0;

/* Next ticket ID to be generated. */
int nextTicketId = 1001;

/* Function prototypes. */
void initializeSystem(void);
void displayMenu(void);
void bookTicket(void);
void addToWaitingList(void);
void displayWaitingList(void);
int  promoteFromWaitingList(int seatNo, Ticket *promotedTicket);
void cancelTicket(void);
void restoreCancelledTicket(void);
void viewAvailableSeats(void);
void searchTicket(void);
void displayBookingHistory(void);
int  findFreeSeat(void);
void addHistory(int ticketId, const char *name, int seatNo, const char *action);
void clearInputBuffer(void);

int main(void)
{
    int choice = 0;
    int result;

    /* Initialize every array and counter before the menu starts. */
    initializeSystem();

    do {
        displayMenu();

        printf("Enter your choice: ");
        result = scanf("%d", &choice);

        if (result == EOF) {
            printf("\nThank you for visiting the Ticket Booking Management System.\n");
            break;
        }

        if (result != 1) {
            printf("\nInvalid input. Please enter a number.\n");
            choice = 0;
            clearInputBuffer();
            continue;
        }

        /* Remove the newline and any extra characters after the number. */
        clearInputBuffer();

        switch (choice) {
            case 1:
                bookTicket();
                break;

            case 2:
                addToWaitingList();
                break;

            case 3:
                displayWaitingList();
                break;

            case 4:
                cancelTicket();
                break;

            case 5:
                restoreCancelledTicket();
                break;

            case 6:
                viewAvailableSeats();
                break;

            case 7:
                searchTicket();
                break;

            case 8:
                displayBookingHistory();
                break;

            case 9:
                printf("\nThank you for visiting the Ticket Booking Management System.\n");
                break;

            default:
                printf("\nInvalid choice. Please select an option from 1 to %d.\n",
                       EXIT_CHOICE);
                break;
        }

        printf("\n");
    } while (choice != EXIT_CHOICE);

    return 0;
}

/* Reset every global array and counter to its starting value. */
void initializeSystem(void)
{
    memset(confirmedTickets, 0, sizeof(confirmedTickets));
    memset(cancelledStack, 0, sizeof(cancelledStack));
    memset(history, 0, sizeof(history));
    memset(waitlist, 0, sizeof(waitlist));
    memset(seatOccupied, 0, sizeof(seatOccupied));

    confirmedCount = 0;
    availableSeats = MAX_SEATS;
    cancelledTop = -1;
    historyCount = 0;
    waitlistFront = 0;
    waitlistRear = -1;
    waitlistCount = 0;
    nextTicketId = 1001;
}

/* Print the main menu. */
void displayMenu(void)
{
    printf("===== TICKET BOOKING MANAGEMENT SYSTEM =====\n");
    printf("1. Book Ticket\n");
    printf("2. Add to Waiting List\n");
    printf("3. Display Waiting List\n");
    printf("4. Cancel Ticket\n");
    printf("5. Restore Cancelled Ticket\n");
    printf("6. View Available Seats\n");
    printf("7. Search Ticket\n");
    printf("8. Display Booking History\n");
    printf("%d. Exit\n", EXIT_CHOICE);
    printf("============================================\n");
}

/* Menu option 1: book one or more tickets. */
void bookTicket(void)
{
    char name[NAME_LEN];
    char another;
    int  age;
    int  seatNo;
    int  ticketId;

    printf("\n--- Book Ticket ---\n");

    while (1) {
        /* Check seat availability before asking for passenger details. */
        seatNo = findFreeSeat();
        if (seatNo == -1) {
            printf("Sorry, no seats are available.\n");
            printf("Please use option 2 to add passengers to the waiting list.\n");
            return;
        }

        printf("Enter passenger name: ");
        if (scanf(" %49[^\n]", name) != 1) {
            printf("Invalid name. Returning to the main menu.\n");
            clearInputBuffer();
            return;
        }

        printf("Enter passenger age: ");
        if (scanf("%d", &age) != 1) {
            printf("Invalid age. Returning to the main menu.\n");
            clearInputBuffer();
            return;
        }
        clearInputBuffer();

        if (age < 1 || age > 120) {
            printf("Age must be between 1 and 120. Returning to the main menu.\n");
            return;
        }

        /* Generate a unique ticket ID. */
        ticketId = nextTicketId++;

        /* Store the ticket in the confirmed tickets array. */
        confirmedTickets[confirmedCount].ticketId = ticketId;
        snprintf(confirmedTickets[confirmedCount].name, NAME_LEN, "%s", name);
        confirmedTickets[confirmedCount].age = age;
        confirmedTickets[confirmedCount].seatNo = seatNo;
        confirmedTickets[confirmedCount].status = STATUS_CONFIRMED;
        confirmedCount++;
        availableSeats--;

        seatOccupied[seatNo] = 1;

        /* Add the booking to the history. */
        addHistory(ticketId, name, seatNo, "BOOKED");

        /* Display the booking confirmation. */
        printf("\nBooking confirmed!\n");
        printf("Ticket ID : %d\n", ticketId);
        printf("Name      : %s\n", name);
        printf("Age       : %d\n", age);
        printf("Seat No.  : %d\n", seatNo);

        /* Allow another booking without leaving option 1. */
        printf("\nBook another ticket? (y/n): ");
        if (scanf(" %c", &another) != 1) {
            clearInputBuffer();
            return;
        }
        clearInputBuffer();

        if (another != 'y' && another != 'Y') {
            return;
        }

        printf("\n");
    }
}

/* Menu option 2: add a passenger to the waiting list queue. */
void addToWaitingList(void)
{
    char name[NAME_LEN];
    int  age;
    int  position;

    printf("\n--- Add to Waiting List ---\n");

    if (waitlistCount >= MAX_WAITLIST) {
        printf("The waiting list is full (%d passengers).\n", MAX_WAITLIST);
        return;
    }

    printf("Enter passenger name: ");
    if (scanf(" %49[^\n]", name) != 1) {
        printf("Invalid name. Returning to the main menu.\n");
        clearInputBuffer();
        return;
    }

    printf("Enter passenger age: ");
    if (scanf("%d", &age) != 1) {
        printf("Invalid age. Returning to the main menu.\n");
        clearInputBuffer();
        return;
    }
    clearInputBuffer();

    if (age < 1 || age > 120) {
        printf("Age must be between 1 and 120. Returning to the main menu.\n");
        return;
    }

    /* Insert at the rear of the circular queue. */
    waitlistRear = (waitlistRear + 1) % MAX_WAITLIST;
    snprintf(waitlist[waitlistRear].name, NAME_LEN, "%s", name);
    waitlist[waitlistRear].age = age;
    waitlistCount++;
    position = waitlistCount;

    /* Ticket ID and seat are 0 because no ticket is assigned yet. */
    addHistory(0, name, 0, "WAITLISTED");

    printf("\nPassenger added to the waiting list.\n");
    printf("Name           : %s\n", name);
    printf("Age            : %d\n", age);
    printf("Queue position : %d\n", position);
    printf("Waiting list   : %d of %d\n", waitlistCount, MAX_WAITLIST);
}

/* Menu option 3: display every passenger in the waiting list queue. */
void displayWaitingList(void)
{
    int i;
    int index;

    printf("\n--- Display Waiting List ---\n");

    if (waitlistCount == 0) {
        printf("The waiting list is empty.\n");
        return;
    }

    printf("Waiting list (%d of %d):\n\n", waitlistCount, MAX_WAITLIST);
    printf("%-10s %-25s %s\n", "Position", "Name", "Age");
    printf("----------------------------------------------\n");

    /* Walk the circular queue from the front. */
    for (i = 0; i < waitlistCount; i++) {
        index = (waitlistFront + i) % MAX_WAITLIST;
        printf("%-10d %-25.25s %d\n",
               i + 1, waitlist[index].name, waitlist[index].age);
    }
}

/* Remove the first waiting-list passenger and book the given free seat.
 * Returns 1 if a passenger was promoted, or 0 if the queue was empty. */
int promoteFromWaitingList(int seatNo, Ticket *promotedTicket)
{
    WaitlistPassenger passenger;
    int               ticketId;

    if (waitlistCount == 0) {
        return 0;
    }

    if (confirmedCount >= MAX_SEATS || availableSeats <= 0) {
        return 0;
    }

    /* Take the passenger at the front of the queue (FIFO). */
    passenger = waitlist[waitlistFront];
    waitlistFront = (waitlistFront + 1) % MAX_WAITLIST;
    waitlistCount--;

    if (waitlistCount == 0) {
        waitlistFront = 0;
        waitlistRear = -1;
    }

    /* Generate a new ticket ID and add the passenger to confirmed tickets. */
    ticketId = nextTicketId++;

    promotedTicket->ticketId = ticketId;
    snprintf(promotedTicket->name, NAME_LEN, "%s", passenger.name);
    promotedTicket->age = passenger.age;
    promotedTicket->seatNo = seatNo;
    promotedTicket->status = STATUS_CONFIRMED;

    confirmedTickets[confirmedCount] = *promotedTicket;
    confirmedCount++;

    seatOccupied[seatNo] = 1;
    availableSeats--;

    addHistory(ticketId, passenger.name, seatNo, "PROMOTED");

    return 1;
}

/* Menu option 4: find a ticket by ID and cancel it. */
void cancelTicket(void)
{
    int    ticketId;
    int    i;
    int    found = -1;
    int    promoted;
    Ticket cancelledTicket;
    Ticket promotedTicket = {0};

    printf("\n--- Cancel Ticket ---\n");

    printf("Enter ticket ID to cancel: ");
    if (scanf("%d", &ticketId) != 1) {
        printf("Invalid ticket ID. Returning to the main menu.\n");
        clearInputBuffer();
        return;
    }
    clearInputBuffer();

    /* Linear search through the confirmed tickets array. */
    for (i = 0; i < confirmedCount; i++) {
        if (confirmedTickets[i].ticketId == ticketId &&
            confirmedTickets[i].status == STATUS_CONFIRMED) {
            found = i;
            break;
        }
    }

    if (found == -1) {
        printf("Ticket ID %d not found in the confirmed tickets.\n", ticketId);
        return;
    }

    if (cancelledTop >= MAX_SEATS - 1) {
        printf("The cancelled ticket stack is full.\n");
        return;
    }

    /* Mark the ticket cancelled and push it onto the stack. */
    confirmedTickets[found].status = STATUS_CANCELLED;
    cancelledTicket = confirmedTickets[found];

    cancelledTop++;
    cancelledStack[cancelledTop] = cancelledTicket;

    /* Free the seat and increase the available seat count. */
    seatOccupied[cancelledTicket.seatNo] = 0;
    availableSeats++;

    /* Add the cancellation to the history. */
    addHistory(cancelledTicket.ticketId, cancelledTicket.name,
               cancelledTicket.seatNo, "CANCELLED");

    /* Remove the ticket from the confirmed tickets array. */
    for (i = found; i < confirmedCount - 1; i++) {
        confirmedTickets[i] = confirmedTickets[i + 1];
    }
    confirmedCount--;

    /* Automatically move the first waiting-list passenger into the seat. */
    promoted = promoteFromWaitingList(cancelledTicket.seatNo, &promotedTicket);

    printf("\nTicket cancelled successfully.\n");
    printf("Ticket ID      : %d\n", cancelledTicket.ticketId);
    printf("Name           : %s\n", cancelledTicket.name);
    printf("Seat No.       : %d\n", cancelledTicket.seatNo);

    if (promoted) {
        printf("\nWaiting-list passenger promoted automatically.\n");
        printf("Ticket ID : %d\n", promotedTicket.ticketId);
        printf("Name      : %s\n", promotedTicket.name);
        printf("Age       : %d\n", promotedTicket.age);
        printf("Seat No.  : %d\n", promotedTicket.seatNo);
    }

    printf("Available seats: %d\n", availableSeats);
}

/* Menu option 5: restore a cancelled ticket by ticket ID. */
void restoreCancelledTicket(void)
{
    int    ticketId;
    int    i;
    int    found = -1;
    int    seatNo;
    Ticket restoredTicket;

    printf("\n--- Restore Cancelled Ticket ---\n");

    if (cancelledTop == -1) {
        printf("No cancelled ticket available for restoration.\n");
        return;
    }

    printf("Enter ticket ID to restore: ");
    if (scanf("%d", &ticketId) != 1) {
        printf("Invalid ticket ID. Returning to the main menu.\n");
        clearInputBuffer();
        return;
    }
    clearInputBuffer();

    /* Linear search through the cancelled ticket stack. */
    for (i = cancelledTop; i >= 0; i--) {
        if (cancelledStack[i].ticketId == ticketId) {
            found = i;
            break;
        }
    }

    if (found == -1) {
        printf("Ticket ID %d not found in the cancelled tickets.\n", ticketId);
        return;
    }

    if (confirmedCount >= MAX_SEATS || availableSeats <= 0) {
        printf("No seats are available, so this ticket cannot be restored.\n");
        return;
    }

    restoredTicket = cancelledStack[found];

    /* Reuse the old seat if it is still free; otherwise use a free seat. */
    if (!seatOccupied[restoredTicket.seatNo]) {
        seatNo = restoredTicket.seatNo;
    } else {
        seatNo = findFreeSeat();
        if (seatNo == -1) {
            printf("No seats are available, so this ticket cannot be restored.\n");
            return;
        }

        printf("Seat %d is no longer available. ", restoredTicket.seatNo);
        printf("The ticket will use seat %d instead.\n", seatNo);
    }

    /* Remove the ticket from the cancelled stack. */
    for (i = found; i < cancelledTop; i++) {
        cancelledStack[i] = cancelledStack[i + 1];
    }
    cancelledTop--;

    /* Change status from cancelled to confirmed and add it back. */
    restoredTicket.status = STATUS_CONFIRMED;
    restoredTicket.seatNo = seatNo;

    confirmedTickets[confirmedCount] = restoredTicket;
    confirmedCount++;

    seatOccupied[seatNo] = 1;
    availableSeats--;

    /* Add the restoration to the history. */
    addHistory(restoredTicket.ticketId, restoredTicket.name,
               restoredTicket.seatNo, "RESTORED");

    printf("\nTicket restored successfully.\n");
    printf("Ticket ID      : %d\n", restoredTicket.ticketId);
    printf("Name           : %s\n", restoredTicket.name);
    printf("Seat No.       : %d\n", restoredTicket.seatNo);
    printf("Available seats: %d\n", availableSeats);
}

/* Menu option 6: show the total, confirmed and available seat counts. */
void viewAvailableSeats(void)
{
    printf("\n--- View Available Seats ---\n");
    printf("Total seats     : %d\n", MAX_SEATS);
    printf("Confirmed seats : %d\n", confirmedCount);
    printf("Available seats : %d\n", availableSeats);
}

/* Menu option 7: search for a confirmed ticket by ticket ID. */
void searchTicket(void)
{
    int ticketId;
    int i;
    int found = -1;

    printf("\n--- Search Ticket ---\n");

    printf("Enter ticket ID to search: ");
    if (scanf("%d", &ticketId) != 1) {
        printf("Invalid ticket ID. Returning to the main menu.\n");
        clearInputBuffer();
        return;
    }
    clearInputBuffer();

    /* Linear search through the confirmed tickets array. */
    for (i = 0; i < confirmedCount; i++) {
        if (confirmedTickets[i].ticketId == ticketId) {
            found = i;
            break;
        }
    }

    if (found == -1) {
        printf("Ticket not found.\n");
        return;
    }

    printf("\nTicket found:\n");
    printf("Ticket ID : %d\n", confirmedTickets[found].ticketId);
    printf("Name      : %s\n", confirmedTickets[found].name);
    printf("Age       : %d\n", confirmedTickets[found].age);
    printf("Seat No.  : %d\n", confirmedTickets[found].seatNo);
    printf("Status    : Confirmed\n");
}

/* Menu option 8: display every booking-history record. */
void displayBookingHistory(void)
{
    int i;

    printf("\n--- Display Booking History ---\n");

    if (historyCount == 0) {
        printf("Booking history is empty.\n");
        return;
    }

    printf("Total records: %d\n\n", historyCount);
    printf("%-5s %-10s %-25s %-7s %s\n",
           "No.", "Ticket ID", "Name", "Seat", "Action");
    printf("--------------------------------------------------------------\n");

    for (i = 0; i < historyCount; i++) {
        printf("%-5d %-10d %-25.25s %-7d %s\n",
               i + 1,
               history[i].ticketId,
               history[i].name,
               history[i].seatNo,
               history[i].action);
    }

    printf("\nNote: Ticket ID 0 means a waiting-list entry.\n");
}

/* Return the first free seat number, or -1 if every seat is taken. */
int findFreeSeat(void)
{
    int seat;

    for (seat = 1; seat <= MAX_SEATS; seat++) {
        if (!seatOccupied[seat]) {
            return seat;
        }
    }

    return -1;
}

/* Append an entry to the booking history.
 * If the history is full, the oldest entry is dropped. */
void addHistory(int ticketId, const char *name, int seatNo, const char *action)
{
    int i;

    if (historyCount >= MAX_HISTORY) {
        for (i = 1; i < MAX_HISTORY; i++) {
            history[i - 1] = history[i];
        }
        historyCount = MAX_HISTORY - 1;
    }

    history[historyCount].ticketId = ticketId;
    snprintf(history[historyCount].name, NAME_LEN, "%s", name);
    history[historyCount].seatNo = seatNo;
    snprintf(history[historyCount].action, ACTION_LEN, "%s", action);
    historyCount++;
}

/* Discard any leftover characters in the input buffer. */
void clearInputBuffer(void)
{
    int c;

    while ((c = getchar()) != '\n' && c != EOF) {
        /* Keep reading until the end of the line. */
    }
}
