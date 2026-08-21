from enum import Enum


class LocationType(str, Enum):
    RESIDENTIAL = "RESIDENTIAL"
    COMMERCIAL = "COMMERCIAL"
    MARKET = "MARKET"
    SCHOOL = "SCHOOL"
    HOSPITAL = "HOSPITAL"
    PUBLIC_AREA = "PUBLIC_AREA"
    DEPOT = "DEPOT"
    INTERSECTION = "INTERSECTION"


class RoadType(str, Enum):
    ARTERIAL = "ARTERIAL"
    COLLECTOR = "COLLECTOR"
    LOCAL = "LOCAL"


class TrafficState(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    JAM = "JAM"


class RoadStatus(str, Enum):
    OPEN = "OPEN"
    SLOW = "SLOW"
    WATERLOGGED = "WATERLOGGED"
    BLOCKED = "BLOCKED"


class DayOfWeek(str, Enum):
    MONDAY = "MONDAY"
    TUESDAY = "TUESDAY"
    WEDNESDAY = "WEDNESDAY"
    THURSDAY = "THURSDAY"
    FRIDAY = "FRIDAY"
    SATURDAY = "SATURDAY"
    SUNDAY = "SUNDAY"


class Season(str, Enum):
    SUMMER = "SUMMER"
    MONSOON = "MONSOON"
    WINTER = "WINTER"
    SPRING = "SPRING"
