"""Sarawak Science Centre educational prototype — OOP domain models.

NOT connected with SSCiEX admission, payment providers, or operational databases.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date, datetime, time, timedelta
from enum import Enum
import random
import uuid


# ---------------------------------------------------------------------------
# R8: Custom Exception Hierarchy
# ---------------------------------------------------------------------------

class ScienceCentreError(Exception):
    """Base exception for Sarawak Science Centre domain errors."""


class BookingError(ScienceCentreError):
    """Raised when a booking or slot state transition cannot be completed."""


class ValidationError(ScienceCentreError):
    """Raised when input values or invariants fail validation."""


class AccessDenied(ScienceCentreError):
    """Raised when an operation is not permitted for the current state or role."""


# ---------------------------------------------------------------------------
# R2 & R7: Visit Policy (@staticmethod and @classmethod)
# ---------------------------------------------------------------------------

class VisitPolicy:
    """Encapsulates opening hours, visit duration, and concurrent capacity rules."""

    DEFAULT_MAX_CONCURRENT: int = 200
    DEFAULT_DURATION_MINUTES: int = 180
    OPENING_TIME: str = "09:00"
    CLOSING_TIME: str = "16:30"

    def __init__(
        self,
        maximum_concurrent: int = DEFAULT_MAX_CONCURRENT,
        duration_minutes: int = DEFAULT_DURATION_MINUTES,
        opens: str = OPENING_TIME,
        closes: str = CLOSING_TIME,
    ) -> None:
        self._maximum_concurrent = 0
        self._duration_minutes = 0
        self.maximum_concurrent = maximum_concurrent
        self.duration_minutes = duration_minutes
        self.opens = opens
        self.closes = closes

    @property
    def maximum_concurrent(self) -> int:
        """Return the maximum concurrent visitors allowed under this policy."""
        return self._maximum_concurrent

    @maximum_concurrent.setter
    def maximum_concurrent(self, value: int) -> None:
        if not isinstance(value, int) or isinstance(value, bool) or not (1 <= value <= 500):
            raise ValidationError("Maximum concurrent capacity must be an integer between 1 and 500.")
        self._maximum_concurrent = value

    @property
    def duration_minutes(self) -> int:
        """Return the standard visit duration in minutes."""
        return self._duration_minutes

    @duration_minutes.setter
    def duration_minutes(self, value: int) -> None:
        if not isinstance(value, int) or isinstance(value, bool) or not (30 <= value <= 480):
            raise ValidationError("Visit duration must be between 30 and 480 minutes.")
        self._duration_minutes = value

    @staticmethod
    def available_starts() -> list[str]:
        """Return valid start times so a 3-hour visit finishes by 16:30."""
        starts = [
            f"{hour:02d}:{minute:02d}"
            for hour in range(9, 14)
            for minute in (0, 30)
            if hour < 13 or minute == 0
        ]
        if "13:30" not in starts:
            starts.append("13:30")
        return starts

    @classmethod
    def validate(cls, day: str, start: str) -> tuple[datetime, datetime]:
        """Validate a visit date and start slot, returning (start_dt, end_dt)."""
        try:
            visit_day = date.fromisoformat(day)
        except ValueError as exc:
            raise ValidationError("Select a valid ISO visit date (YYYY-MM-DD).") from exc

        if visit_day.weekday() == 0:
            raise ValidationError("The science centre is closed to public visitors on Mondays.")
        if visit_day < date.today():
            raise ValidationError("Select today or a future date.")
        if start not in cls.available_starts():
            raise ValidationError("Select a valid 3-hour entry time between 09:00 and 13:30.")

        start_dt = datetime.fromisoformat(f"{day}T{start}")
        end_dt = start_dt + timedelta(minutes=cls.DEFAULT_DURATION_MINUTES)
        return start_dt, end_dt


# ---------------------------------------------------------------------------
# R1, R2, R3: Visitor, OKU Profile, Membership, and Feedback Models
# ---------------------------------------------------------------------------

class DisabilityProfile:
    """Stores accessibility and OKU registration details for a visitor."""

    DEFAULT_SUPPORT_NOTE: str = "Standard accessibility assistance"

    def __init__(self, registration_num: str, disability_type: str, support_needs: str = "") -> None:
        self._registration_num = ""
        self._disability_type = ""
        self.registration_num = registration_num
        self.disability_type = disability_type
        self.support_needs = support_needs or self.DEFAULT_SUPPORT_NOTE

    @property
    def registration_num(self) -> str:
        """Return the normalized registration number."""
        return self._registration_num

    @registration_num.setter
    def registration_num(self, value: str) -> None:
        cleaned = str(value).strip().upper()
        if len(cleaned) < 4:
            raise ValidationError("Please enter a valid OKU Card Number (at least 4 characters).")
        self._registration_num = cleaned

    @property
    def disability_type(self) -> str:
        """Return the recorded disability category."""
        return self._disability_type

    @disability_type.setter
    def disability_type(self, value: str) -> None:
        cleaned = str(value).strip()
        if not cleaned:
            raise ValidationError("Disability type cannot be empty.")
        self._disability_type = cleaned

    def to_dict(self) -> dict[str, str]:
        """Serialize the accessibility profile into a dictionary."""
        return {
            "registration_num": self._registration_num,
            "disability_type": self._disability_type,
            "support_needs": self.support_needs,
        }


class Membership:
    """Represents a prototype visitor membership subscription."""

    DEFAULT_TERM_DAYS: int = 365

    def __init__(self, member_id: str | None = None, expiry_date: date | None = None) -> None:
        self.member_id: str = member_id or f"MEMS{random.randint(1001, 9999)}"
        self.expiry_date: date = expiry_date or (date.today() + timedelta(days=self.DEFAULT_TERM_DAYS))

    def is_active(self) -> bool:
        """Return True if the membership has not expired as of today."""
        return date.today() <= self.expiry_date

    def renew_subscription(self, days: int = DEFAULT_TERM_DAYS) -> dict[str, str | bool]:
        """Extend the membership expiry date and return its updated state."""
        if days <= 0:
            raise ValidationError("Renewal period must be greater than 0 days.")
        base_date = self.expiry_date if self.is_active() else date.today()
        self.expiry_date = base_date + timedelta(days=days)
        return self.to_dict()

    def to_dict(self) -> dict[str, str | bool]:
        """Serialize membership details."""
        return {
            "member_id": self.member_id,
            "expiry_date": self.expiry_date.isoformat(),
            "is_active": self.is_active(),
        }


class Feedback:
    """Represents visitor feedback and a star rating for a visit."""

    MIN_RATING: int = 1
    MAX_RATING: int = 5

    def __init__(self, user_id: str, rating: int, comment: str) -> None:
        if not str(user_id).strip():
            raise ValidationError("User ID is required for feedback.")
        cleaned_comment = str(comment).strip()
        if not cleaned_comment:
            raise ValidationError("Feedback comment cannot be empty.")

        self._rating = 0
        self.rating = rating
        self.feedback_id: str = f"FB{random.randint(1001, 9999)}"
        self.user_id: str = str(user_id).strip()
        self.comment: str = cleaned_comment
        self.submitted_date: str = date.today().isoformat()

    @property
    def rating(self) -> int:
        """Return the visitor rating (1 to 5)."""
        return self._rating

    @rating.setter
    def rating(self, value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or not (self.MIN_RATING <= value <= self.MAX_RATING):
            raise ValidationError("Rating must be an integer between 1 and 5.")
        self._rating = value

    def to_dict(self) -> dict[str, str | int]:
        """Serialize feedback details."""
        return {
            "feedback_id": self.feedback_id,
            "user_id": self.user_id,
            "rating": self._rating,
            "comment": self.comment,
            "submitted_date": self.submitted_date,
        }


class User:
    """Represents a registered visitor in the educational prototype."""

    ID_PREFIX: str = "U"

    def __init__(self, name: str, phone_num: str, email: str) -> None:
        cleaned_name = str(name).strip()
        cleaned_phone = str(phone_num).strip()
        cleaned_email = str(email).strip().lower()
        if not cleaned_name or not cleaned_phone or "@" not in cleaned_email:
            raise ValidationError("Please provide a valid full name, phone number, and email.")

        self.user_id: str = f"{self.ID_PREFIX}{random.randint(1001, 9999)}"
        self.name: str = cleaned_name
        self.phone_num: str = cleaned_phone
        self.email: str = cleaned_email
        self.disability_profile: DisabilityProfile | None = None
        self.membership: Membership | None = None
        self.feedback_history: list[Feedback] = []

    def link_oku_profile(
        self,
        registration_num: str,
        disability_type: str,
        support_needs: str = "",
    ) -> DisabilityProfile:
        """Attach an accessibility profile to this visitor."""
        self.disability_profile = DisabilityProfile(registration_num, disability_type, support_needs)
        return self.disability_profile

    def join_ssciex_membership(self) -> Membership:
        """Create and attach a new prototype membership."""
        self.membership = Membership()
        return self.membership

    def submit_feedback(self, rating: int, comment: str) -> Feedback:
        """Record a new feedback entry for this visitor."""
        entry = Feedback(self.user_id, rating, comment)
        self.feedback_history.append(entry)
        return entry

    def to_dict(self) -> dict:
        """Serialize user profile, membership, and feedback history."""
        return {
            "user_id": self.user_id,
            "name": self.name,
            "phone_num": self.phone_num,
            "email": self.email,
            "disability_profile": self.disability_profile.to_dict() if self.disability_profile else None,
            "membership": self.membership.to_dict() if self.membership else None,
            "feedback_history": [item.to_dict() for item in self.feedback_history],
        }


# ---------------------------------------------------------------------------
# R1, R2, R3, R7: Booking Lifecycle & Validated Properties
# ---------------------------------------------------------------------------

class BookingStatus(Enum):
    """Lifecycle states for a visitor booking."""

    PENDING = "PENDING"
    CONFIRMED = "CONFIRMED"
    CANCELLED = "CANCELLED"
    TICKETS_ISSUED = "TICKETS_ISSUED"


class BookingChannel(Enum):
    """Channels through which a booking can be placed."""

    ONLINE = "ONLINE"
    COUNTER = "COUNTER"


class Booking:
    """Domain model managing a visitor reservation and its state transitions."""

    MAX_GROUP_SIZE: int = 50
    DEFAULT_UNIT_PRICE: float = 50.0

    def __init__(
        self,
        booking_id: str,
        booking_date: date,
        total_pax: int,
        channel: BookingChannel = BookingChannel.ONLINE,
        unit_price: float = DEFAULT_UNIT_PRICE,
        quantity: int | None = None,
    ) -> None:
        if not str(booking_id).strip():
            raise ValidationError("Booking ID cannot be empty.")
        if not isinstance(booking_date, date):
            raise ValidationError("Booking date must be a valid date instance.")
        if not isinstance(channel, BookingChannel):
            raise ValidationError("Channel must be a valid BookingChannel.")

        self._booking_id: str = str(booking_id).strip()
        self._booking_date: date = booking_date
        self._channel: BookingChannel = channel
        self._status: BookingStatus | None = None

        self._total_pax: int = 0
        self._quantity: int = 0
        self._unit_price: float = 0.0

        self.total_pax = total_pax
        self.quantity = quantity if quantity is not None else total_pax
        self.unit_price = unit_price

    @property
    def booking_id(self) -> str:
        """Return the booking identifier."""
        return self._booking_id

    @property
    def booking_date(self) -> date:
        """Return the scheduled visit date."""
        return self._booking_date

    @property
    def status(self) -> BookingStatus | None:
        """Return the current booking status."""
        return self._status

    @property
    def channel(self) -> BookingChannel:
        """Return the booking channel."""
        return self._channel

    @property
    def total_pax(self) -> int:
        """Return total headcount for the booking."""
        return self._total_pax

    @total_pax.setter
    def total_pax(self, value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= self.MAX_GROUP_SIZE):
            raise ValidationError(f"Total pax must be an integer from 1 to {self.MAX_GROUP_SIZE}.")
        self._total_pax = value

    @property
    def quantity(self) -> int:
        """Return chargeable ticket quantity."""
        return self._quantity

    @quantity.setter
    def quantity(self, value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= self.MAX_GROUP_SIZE):
            raise ValidationError(f"Quantity must be an integer from 1 to {self.MAX_GROUP_SIZE}.")
        self._quantity = value

    @property
    def unit_price(self) -> float:
        """Return per-unit price in demo currency."""
        return self._unit_price

    @unit_price.setter
    def unit_price(self, value: float) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValidationError("Unit price must be a non-negative number.")
        self._unit_price = round(float(value), 2)

    @property
    def total_charges(self) -> float:
        """Compute total charges dynamically from quantity and unit price."""
        return self.calculate_total()

    @classmethod
    def from_policy(
        cls,
        booking_id: str,
        day: str,
        start: str,
        quantity: int,
        channel: BookingChannel = BookingChannel.ONLINE,
        unit_price: float = DEFAULT_UNIT_PRICE,
    ) -> tuple[Booking, tuple[datetime, datetime]]:
        """Validate policy window first, then construct a Booking."""
        window = VisitPolicy.validate(day, start)
        booking = cls(
            booking_id=booking_id,
            booking_date=window[0].date(),
            total_pax=quantity,
            channel=channel,
            unit_price=unit_price,
            quantity=quantity,
        )
        return booking, window

    def _status_label(self) -> str:
        return self._status.value if self._status is not None else "NONE"

    def calculate_total(self) -> float:
        """Calculate rounded total charges for the booking."""
        return round(self._quantity * self._unit_price, 2)

    def create_booking(self) -> dict:
        """Move an uninitialized booking into PENDING."""
        if self._status is not None:
            raise BookingError(f"Booking cannot be created from state {self._status_label()}.")
        self._status = BookingStatus.PENDING
        return self.to_dict()

    def confirm_booking(self) -> dict:
        """Confirm a PENDING booking."""
        if self._status != BookingStatus.PENDING:
            raise BookingError(f"Booking cannot be confirmed from state {self._status_label()}.")
        self._status = BookingStatus.CONFIRMED
        return self.to_dict()

    def cancel_booking(self) -> dict:
        """Cancel a PENDING or CONFIRMED booking."""
        if self._status not in (BookingStatus.PENDING, BookingStatus.CONFIRMED):
            raise BookingError(f"Booking cannot be cancelled from state {self._status_label()}.")
        self._status = BookingStatus.CANCELLED
        return self.to_dict()

    def issue_tickets(self) -> dict:
        """Issue tickets for a CONFIRMED booking."""
        if self._status != BookingStatus.CONFIRMED:
            raise BookingError(
                f"Tickets can only be issued for confirmed bookings from state {self._status_label()}."
            )
        self._status = BookingStatus.TICKETS_ISSUED
        return self.to_dict()

    def to_dict(self) -> dict:
        """Serialize booking details."""
        return {
            "booking_id": self._booking_id,
            "booking_date": self._booking_date.isoformat(),
            "total_pax": self._total_pax,
            "quantity": self._quantity,
            "unit_price": self._unit_price,
            "total_charges": self.total_charges,
            "channel": self._channel.value,
            "status": self._status_label(),
        }


# ---------------------------------------------------------------------------
# R1, R2, R3: Labs, Attractions, Events, and TimeSlots
# ---------------------------------------------------------------------------

class Lab:
    """Represents a science discovery laboratory with capacity limits."""

    MAX_ALLOWED_CAPACITY: int = 200

    def __init__(self, lab_id: str, lab_name: str, max_capacity: int) -> None:
        cleaned_id = str(lab_id).strip()
        cleaned_name = str(lab_name).strip()
        if not cleaned_id or not cleaned_name:
            raise ValidationError("Lab ID and lab name cannot be empty.")

        self._lab_id: str = cleaned_id
        self._lab_name: str = cleaned_name
        self._max_capacity: int = 1
        self.max_capacity = max_capacity

    @property
    def lab_id(self) -> str:
        """Return the lab identifier."""
        return self._lab_id

    @property
    def lab_name(self) -> str:
        """Return the lab name."""
        return self._lab_name

    @property
    def max_capacity(self) -> int:
        """Return the maximum capacity of the lab."""
        return self._max_capacity

    @max_capacity.setter
    def max_capacity(self, value: int) -> None:
        if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= self.MAX_ALLOWED_CAPACITY):
            raise ValidationError(f"Lab max_capacity must be between 1 and {self.MAX_ALLOWED_CAPACITY}.")
        self._max_capacity = value

    def to_dict(self) -> dict[str, str | int]:
        """Serialize lab metadata."""
        return {
            "lab_id": self._lab_id,
            "lab_name": self._lab_name,
            "max_capacity": self._max_capacity,
        }


class MainAttraction:
    """Represents an exhibit or main attraction within the science centre."""

    DEFAULT_CAPACITY: int = 30

    def __init__(
        self,
        attraction_name: str,
        description: str,
        location: str,
        capacity: int = DEFAULT_CAPACITY,
    ) -> None:
        if not str(attraction_name).strip() or not str(description).strip() or not str(location).strip():
            raise ValidationError("Attraction name, description, and location are required.")
        if isinstance(capacity, bool) or not isinstance(capacity, int) or capacity <= 0:
            raise ValidationError("Attraction capacity must be greater than 0.")

        self.attraction_name: str = str(attraction_name).strip()
        self.description: str = str(description).strip()
        self.location: str = str(location).strip()
        self.capacity: int = capacity

    def get_attraction_details(self) -> str:
        """Return a formatted summary string of the attraction."""
        return (
            f"Attraction: {self.attraction_name} | "
            f"Location: {self.location} | "
            f"Capacity: {self.capacity} | "
            f"Description: {self.description}"
        )

    def to_dict(self) -> dict[str, str | int]:
        """Serialize attraction details."""
        return {
            "attraction_name": self.attraction_name,
            "description": self.description,
            "location": self.location,
            "capacity": self.capacity,
        }


MAIN_ATTRACTIONS: list[MainAttraction] = [
    MainAttraction(
        "Hydroelectric Mini-Dam",
        "Energy transformation: How moving water can rotate a turbine and generate electricity.",
        "Level One",
        200,
    ),
    MainAttraction(
        "Dinosaur Discovery",
        "Palaeontology & evolution: Discover how fossils and models help scientists interpret prehistoric life.",
        "Ground floor",
        30,
    ),
    MainAttraction(
        "Forces & Elasticity",
        "Motion and springs: Change an applied force in a digital spring simulator.",
        "Level One",
        40,
    ),
    MainAttraction(
        "Water Vortex",
        "Fluid dynamics: Watch how rotating flows form a vortex.",
        "Ground floor",
        50,
    ),
    MainAttraction(
        "Mirror Maze",
        "Reflection & optics: Predict where light rays travel when reflected.",
        "Ground/Level 1",
        10,
    ),
    MainAttraction(
        "Colour Spinner",
        "Colour perception: Investigate how a rapidly rotating wheel can blend colours visually.",
        "Level One",
        30,
    ),
    MainAttraction(
        "Geopark & Earth",
        "Earth science: Explore the geology of the Sarawak Delta Geopark.",
        "Ground floor",
        40,
    ),
    MainAttraction(
        "Borneo Biodiversity",
        "Environmental science: Understand relationships between species and habitats.",
        "Ground floor",
        200,
    ),
    MainAttraction(
        "Sound Waves",
        "Frequency & vibrations: Change a sine wave frequency in a safe on-screen experiment.",
        "Level One",
        20,
    ),
]


class Event:
    """Represents a scheduled educational event or programme."""

    ALLOWED_EVENT_IDS: tuple[str, ...] = ("1", "2", "3")

    def __init__(self, event_id: str | int, event_name: str, description: str, location: str) -> None:
        normalized_id = str(event_id).strip()
        if normalized_id not in self.ALLOWED_EVENT_IDS:
            raise ValidationError("event_id must be 1, 2, or 3.")

        cleaned_name = str(event_name).strip()
        cleaned_desc = str(description).strip()
        cleaned_loc = str(location).strip()
        if not cleaned_name or not cleaned_desc or not cleaned_loc:
            raise ValidationError("event_name, description, and location cannot be empty.")

        self._event_id: str = normalized_id
        self._event_name: str = cleaned_name
        self._description: str = cleaned_desc
        self._location: str = cleaned_loc

    @property
    def event_id(self) -> str:
        """Return the event identifier."""
        return self._event_id

    @property
    def event_name(self) -> str:
        """Return the event name."""
        return self._event_name

    @property
    def description(self) -> str:
        """Return the event description."""
        return self._description

    @property
    def location(self) -> str:
        """Return the event location."""
        return self._location

    def get_event_details(self) -> str:
        """Return a formatted summary of the event."""
        return (
            f"Event #{self._event_id}: {self._event_name} | "
            f"Location: {self._location} | "
            f"Description: {self._description}"
        )

    def to_dict(self) -> dict[str, str]:
        """Serialize event details."""
        return {
            "event_id": self._event_id,
            "event_name": self._event_name,
            "description": self._description,
            "location": self._location,
        }


class TimeSlot:
    """Manages capacity allocations for a lab or attraction during a time window."""

    MAX_CAPACITY: int = 200
    MAX_DURATION_MINUTES: int = 60
    CLOSING_TIME: time = time(16, 30)

    def __init__(
        self,
        start_time: datetime,
        end_time: datetime,
        lab: Lab | None = None,
        attraction: MainAttraction | None = None,
    ) -> None:
        if end_time <= start_time:
            raise ValidationError("End time must be after start time.")
        if start_time.date() != end_time.date():
            raise ValidationError("TimeSlot must start and end on the same day.")
        if start_time.weekday() == 0:
            raise ValidationError("The science centre is closed to public visitors on Mondays.")
        if end_time - start_time > timedelta(minutes=self.MAX_DURATION_MINUTES):
            raise ValidationError("Group slot duration cannot be more than 1 hour (60 minutes).")
        if end_time > datetime.combine(start_time.date(), self.CLOSING_TIME):
            raise ValidationError("TimeSlot cannot extend past 16:30.")
        if (lab is None) == (attraction is None):
            raise ValidationError("TimeSlot must be associated with either a lab or an attraction, but not both.")

        venue_capacity = lab.max_capacity if lab is not None else attraction.capacity
        initial_capacity = min(self.MAX_CAPACITY, venue_capacity)

        self._start_time: datetime = start_time
        self._end_time: datetime = end_time
        self._lab: Lab | None = lab
        self._attraction: MainAttraction | None = attraction
        self._max_slot_capacity: int = initial_capacity
        self._available_capacity: int = initial_capacity
        self._group_allocations: dict[str, int] = {}

    @property
    def start_time(self) -> datetime:
        """Return the slot start datetime."""
        return self._start_time

    @property
    def end_time(self) -> datetime:
        """Return the slot end datetime."""
        return self._end_time

    @property
    def available_capacity(self) -> int:
        """Return remaining unallocated capacity in the slot."""
        return self._available_capacity

    @property
    def group_allocations(self) -> dict[str, int]:
        """Return a copy of current group headcount allocations."""
        return dict(self._group_allocations)

    def check_availability(self, pax: int) -> bool:
        """Return True if pax fits within remaining slot capacity."""
        if isinstance(pax, bool) or not isinstance(pax, int) or pax <= 0:
            raise ValidationError("Visitor count (pax) must be greater than 0.")
        return pax <= self._available_capacity

    def assign_group(self, group_id: str, pax: int) -> bool:
        """Assign pax for a group if capacity permits."""
        cleaned_group = str(group_id).strip()
        if not cleaned_group:
            raise ValidationError("group_id cannot be empty.")
        if not self.check_availability(pax):
            return False

        self._group_allocations[cleaned_group] = self._group_allocations.get(cleaned_group, 0) + pax
        self._available_capacity -= pax
        return True

    def release_group(self, group_id: str) -> int:
        """Release an assigned group's capacity and return released pax."""
        cleaned_group = str(group_id).strip()
        if cleaned_group not in self._group_allocations:
            raise BookingError(f"Group '{cleaned_group}' is not assigned to this time slot.")

        released = self._group_allocations.pop(cleaned_group)
        self._available_capacity = min(self._max_slot_capacity, self._available_capacity + released)
        return released

    def group_slot_label(self, group_id: str) -> str:
        """Return a formatted label for an assigned group."""
        cleaned_group = str(group_id).strip()
        if cleaned_group not in self._group_allocations:
            raise BookingError(f"Group '{cleaned_group}' is not assigned to this time slot.")
        pax = self._group_allocations[cleaned_group]
        return (
            f"{cleaned_group} ({pax} pax): "
            f"{self._start_time.strftime('%Y-%m-%d %H:%M')} - {self._end_time.strftime('%H:%M')}"
        )


# ---------------------------------------------------------------------------
# R1, R3: Ticket and Receipt Models
# ---------------------------------------------------------------------------

class Ticket:
    """Represents a single admission ticket with validated pricing."""

    def __init__(self, ticket_id: str, ticket_type: str, price: float) -> None:
        if not str(ticket_id).strip() or not str(ticket_type).strip():
            raise ValidationError("Ticket ID and ticket type cannot be empty.")
        self._ticket_id: str = str(ticket_id).strip()
        self._ticket_type: str = str(ticket_type).strip()
        self._price: float = 0.0
        self.price = price

    @property
    def ticket_id(self) -> str:
        """Return ticket ID."""
        return self._ticket_id

    @property
    def ticket_type(self) -> str:
        """Return ticket category/type."""
        return self._ticket_type

    @property
    def price(self) -> float:
        """Return ticket price."""
        return self._price

    @price.setter
    def price(self, value: float) -> None:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
            raise ValidationError("Ticket price cannot be negative.")
        self._price = round(float(value), 2)

    def format_ticket(self) -> str:
        """Format ticket details as text."""
        return (
            f"--- TICKET ---\n"
            f"Ticket ID  : {self._ticket_id}\n"
            f"Ticket Type: {self._ticket_type}\n"
            f"Price      : {self._price:.2f}\n"
            f"--------------"
        )


class Receipt:
    """Represents a simulated payment receipt."""

    def __init__(self, receipt_id: str, payment_date: datetime, amount_paid: float) -> None:
        if not str(receipt_id).strip():
            raise ValidationError("Receipt ID cannot be empty.")
        if isinstance(amount_paid, bool) or not isinstance(amount_paid, (int, float)) or amount_paid < 0:
            raise ValidationError("Amount paid cannot be negative.")

        self._receipt_id: str = str(receipt_id).strip()
        self._payment_date: datetime = payment_date
        self._amount_paid: float = round(float(amount_paid), 2)

    @property
    def receipt_id(self) -> str:
        """Return receipt ID."""
        return self._receipt_id

    @property
    def payment_date(self) -> datetime:
        """Return payment timestamp."""
        return self._payment_date

    @property
    def amount_paid(self) -> float:
        """Return amount paid."""
        return self._amount_paid

    def format_receipt(self) -> str:
        """Format receipt details as text."""
        return (
            f"--- RECEIPT ---\n"
            f"Receipt ID : {self._receipt_id}\n"
            f"Date       : {self._payment_date.strftime('%Y-%m-%d %H:%M:%S')}\n"
            f"Amount Paid: {self._amount_paid:.2f}\n"
            f"---------------"
        )


# ---------------------------------------------------------------------------
# R4, R5, R6: Abstraction, Multi-Level Inheritance, and Polymorphism
# ---------------------------------------------------------------------------

class PaymentStatus(Enum):
    """Status values for simulated payment attempts."""

    PENDING = "PENDING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class Payment(ABC):
    """Abstract base class defining the payment interface (R4)."""

    CURRENCY_LABEL: str = "DEMO_UNIT"

    def __init__(self, payment_id: str, amount: float) -> None:
        if not str(payment_id).strip():
            raise ValidationError("Payment ID cannot be empty.")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or amount <= 0:
            raise ValidationError("Payment amount must be greater than 0.")

        self._payment_id: str = str(payment_id).strip()
        self._amount: float = round(float(amount), 2)
        self._payment_status: PaymentStatus = PaymentStatus.PENDING

    @property
    def payment_id(self) -> str:
        """Return the payment identifier."""
        return self._payment_id

    @property
    def amount(self) -> float:
        """Return the payment amount."""
        return self._amount

    @property
    def payment_status(self) -> PaymentStatus:
        """Return current payment status."""
        return self._payment_status

    @abstractmethod
    def make_payment(self) -> bool:
        """Execute a simulated payment attempt and update status."""

    @abstractmethod
    def describe_method(self) -> str:
        """Return a human-readable description of the payment method."""

    def summary_line(self) -> str:
        """Return a single-line summary of this payment."""
        return (
            f"{self.describe_method()} | ID: {self._payment_id} | "
            f"Amount: {self._amount:.2f} | Status: {self._payment_status.value}"
        )

    def generate_receipt(self) -> Receipt | None:
        """Generate a Receipt only when payment is COMPLETED."""
        if self._payment_status != PaymentStatus.COMPLETED:
            return None
        receipt_id = f"RCP-{uuid.uuid4().hex[:8].upper()}"
        return Receipt(
            receipt_id=receipt_id,
            payment_date=datetime.now(),
            amount_paid=self._amount,
        )


class ElectronicPayment(Payment, ABC):
    """Intermediate abstract class for electronic payment channels (R5 depth >= 2)."""

    def __init__(self, payment_id: str, amount: float, reference_num: str) -> None:
        super().__init__(payment_id, amount)
        cleaned_ref = str(reference_num).strip()
        if not cleaned_ref:
            raise ValidationError("Electronic reference number cannot be empty.")
        self._reference_num: str = cleaned_ref

    @property
    def reference_num(self) -> str:
        """Return the electronic transaction reference number."""
        return self._reference_num


class CashPayment(Payment):
    """Concrete cash payment subclass directly under Payment (R5)."""

    def __init__(self, payment_id: str, amount: float, cash_received: float) -> None:
        super().__init__(payment_id, amount)
        if isinstance(cash_received, bool) or not isinstance(cash_received, (int, float)) or cash_received < 0:
            raise ValidationError("Cash received cannot be negative.")
        self._cash_received: float = round(float(cash_received), 2)

    @property
    def cash_received(self) -> float:
        """Return cash tendered."""
        return self._cash_received

    def describe_method(self) -> str:
        """Describe cash counter payment."""
        return "Counter Cash (Demo)"

    def calculate_change(self) -> float:
        """Return change due if cash_received covers amount, else 0.0."""
        if self._cash_received < self._amount:
            return 0.0
        return round(self._cash_received - self._amount, 2)

    def make_payment(self) -> bool:
        """Complete payment if cash_received >= amount."""
        if self._cash_received >= self._amount:
            self._payment_status = PaymentStatus.COMPLETED
            return True
        self._payment_status = PaymentStatus.FAILED
        return False


class CardPayment(ElectronicPayment):
    """Concrete card payment subclass inheriting from ElectronicPayment (R5 depth 2)."""

    def __init__(
        self,
        payment_id: str,
        amount: float,
        reference_num: str,
        masked_card_num: str,
        card_type: str,
        approval_code: str,
    ) -> None:
        super().__init__(payment_id, amount, reference_num)
        self._masked_card_num: str = str(masked_card_num).strip()
        self._card_type: str = str(card_type).strip()
        self._approval_code: str = str(approval_code).strip()

    @property
    def masked_card_num(self) -> str:
        """Return masked card number."""
        return self._masked_card_num

    @property
    def card_type(self) -> str:
        """Return card brand/type."""
        return self._card_type

    @property
    def approval_code(self) -> str:
        """Return demo approval code."""
        return self._approval_code

    def describe_method(self) -> str:
        """Describe card payment."""
        return f"Card ({self._card_type} {self._masked_card_num}) [Demo]"

    def verify_card(self) -> bool:
        """Check that required card fields are present."""
        return bool(self._masked_card_num and self._card_type and self._approval_code)

    def make_payment(self) -> bool:
        """Complete payment if card details are valid."""
        if self._amount > 0 and self.verify_card():
            self._payment_status = PaymentStatus.COMPLETED
            return True
        self._payment_status = PaymentStatus.FAILED
        return False


class QRPayment(ElectronicPayment):
    """Concrete QR payment subclass inheriting from ElectronicPayment (R5 depth 2)."""

    def __init__(
        self,
        payment_id: str,
        amount: float,
        reference_num: str,
        qr_code: str,
        transaction_id: str,
    ) -> None:
        super().__init__(payment_id, amount, reference_num)
        self._qr_code: str = str(qr_code).strip()
        self._transaction_id: str = str(transaction_id).strip()

    @property
    def qr_code(self) -> str:
        """Return QR payload identifier."""
        return self._qr_code

    @property
    def transaction_id(self) -> str:
        """Return transaction identifier."""
        return self._transaction_id

    def describe_method(self) -> str:
        """Describe QR payment."""
        return f"QR Pass ({self._transaction_id}) [Demo]"

    def verify_qr(self) -> bool:
        """Check that required QR fields are present."""
        return bool(self._qr_code and self._reference_num and self._transaction_id)

    def make_payment(self) -> bool:
        """Complete payment if QR details are valid."""
        if self._amount > 0 and self.verify_qr():
            self._payment_status = PaymentStatus.COMPLETED
            return True
        self._payment_status = PaymentStatus.FAILED
        return False


def process_payments(payments: list[Payment]) -> list[str]:
    """Process a polymorphic list of Payment subclasses using shared methods (R6)."""
    outcomes: list[str] = []
    for payment in payments:
        succeeded = payment.make_payment()
        receipt = payment.generate_receipt()
        receipt_note = f"Receipt: {receipt.receipt_id}" if receipt else "No receipt"
        outcomes.append(f"{payment.summary_line()} -> success={succeeded} ({receipt_note})")
    return outcomes


# ---------------------------------------------------------------------------
# R8 & R9: Exception Demo & Optional Console Menu Interface
# ---------------------------------------------------------------------------

def demonstrate_exception_handling() -> list[str]:
    """Show custom exceptions being raised and caught cleanly."""
    messages: list[str] = []
    try:
        VisitPolicy.validate("2026-12-21", "10:00")  # Monday check
    except ValidationError as exc:
        messages.append(f"Caught ValidationError: {exc}")

    try:
        booking = Booking("B-101", date.today() + timedelta(days=2), total_pax=3)
        booking.confirm_booking()  # Invalid transition before create_booking()
    except BookingError as exc:
        messages.append(f"Caught BookingError: {exc}")

    return messages


def run_console_menu() -> None:
    """Optional menu-driven console interface separated from domain classes (R9)."""
    sample_booking: Booking | None = None

    while True:
        print("\n=== Sarawak Science Centre Prototype (Console Menu) ===")
        print("1. Create sample booking")
        print("2. Confirm & issue tickets for booking")
        print("3. Run polymorphic payment demo")
        print("4. Run exception handling demo")
        print("5. Exit")
        choice = input("Choose an option (1-5): ").strip()

        try:
            if choice == "1":
                day_str = input("Visit date (YYYY-MM-DD, e.g. 2026-12-22): ").strip()
                slot_str = input("Start slot (HH:MM, e.g. 10:00): ").strip()
                qty = int(input("Group size (1-50): ").strip())
                sample_booking, window = Booking.from_policy("BK-DEMO-1", day_str, slot_str, qty)
                sample_booking.create_booking()
                print("Created:", sample_booking.to_dict(), "Window:", window[0], "to", window[1])
            elif choice == "2":
                if sample_booking is None:
                    raise BookingError("Create a booking first (Option 1).")
                sample_booking.confirm_booking()
                sample_booking.issue_tickets()
                print("Updated:", sample_booking.to_dict())
            elif choice == "3":
                demo_list: list[Payment] = [
                    CashPayment("PAY-1", 50.0, 60.0),
                    CardPayment("PAY-2", 50.0, "REF-200", "**** 4242", "Visa", "APP123"),
                    QRPayment("PAY-3", 50.0, "REF-300", "QR-PAYLOAD-01", "TXN-999"),
                ]
                for line in process_payments(demo_list):
                    print(line)
            elif choice == "4":
                for line in demonstrate_exception_handling():
                    print(line)
            elif choice == "5":
                break
            else:
                print("Invalid option. Enter 1 to 5.")
        except ScienceCentreError as exc:
            print(f"Handled error: {exc}")
        except ValueError as exc:
            print(f"Input error: {exc}")