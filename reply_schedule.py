"""Interpret WhatsApp schedules using the worker's clock or a specified local timezone."""

from datetime import datetime
import math
import re
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


WALL_CLOCK = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]\Z")


def _zone(name):
    if name is None:
        return None
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, TypeError, ValueError) as error:
        raise ValueError("Use an IANA timezone such as Asia/Jakarta.") from error


def get_local_time(timezone=None):
    stamp = int(time.time())
    local = datetime.fromtimestamp(stamp, _zone(timezone))
    if timezone is None:
        local = local.astimezone()
    return {"now": local.isoformat(), "timezone": timezone or local.tzname(), "epoch_seconds": stamp}


def _local_timestamp(value, zone):
    try:
        local = datetime.fromisoformat(value)
    except (TypeError, ValueError) as error:
        raise ValueError("Use a local date or date and time in ISO format.") from error
    if local.tzinfo is not None:
        return int(local.timestamp())
    stamps = {local.replace(tzinfo=zone, fold=fold).timestamp() for fold in (0, 1)}
    stamps = {stamp for stamp in stamps if datetime.fromtimestamp(stamp, zone).replace(tzinfo=None) == local}
    if len(stamps) != 1:
        raise ValueError("This local time is ambiguous or unavailable. Include a valid UTC offset.")
    return int(stamps.pop())


def _command_time(args):
    sent = args.get("_command_sent_at")
    if type(sent) is not int or sent <= 0:
        raise ValueError("A relative schedule needs the original WhatsApp message time.")
    return sent


def make_run_time(args):
    if len(args.keys() & {"run_at_local", "run_after_seconds"}) != 1:
        raise ValueError("Specify one local date and time or a delay for this send.")
    if "run_at_local" in args:
        return _local_timestamp(args["run_at_local"], _zone(args.get("timezone")))
    delay = args["run_after_seconds"]
    if type(delay) is not int or delay < 0:
        raise ValueError("The send delay must be a nonnegative whole number of seconds.")
    return _command_time(args) + delay


def make_schedule(args):
    fields = args.keys()
    relative = fields & {"start_after_seconds", "duration_seconds"}
    absolute = fields & {"starts_at_local", "ends_at_local"}
    weekly = fields & {"weekdays", "start_time", "end_time"}
    if sum(map(bool, (relative, absolute, weekly))) != 1:
        raise ValueError("Specify one relative, local date/time, or weekly reply schedule.")
    timezone = args.get("timezone")
    if weekly:
        _zone(timezone)
        days, start, end = args.get("weekdays"), args.get("start_time"), args.get("end_time")
        if not isinstance(days, list) or not days or any(type(day) is not int or not 1 <= day <= 7 for day in days):
            raise ValueError("Specify weekdays as ISO day numbers from 1 (Monday) to 7 (Sunday).")
        if not all(isinstance(clock, str) and WALL_CLOCK.fullmatch(clock) for clock in (start, end)):
            raise ValueError("Specify a weekly start and end time in HH:MM format.")
        return {"weekly": {"weekdays": sorted(set(days)), "start_time": start, "end_time": end,
                           "timezone": timezone}}
    if relative:
        sent = _command_time(args)
        delay = args.get("start_after_seconds", 0)
        duration = args.get("duration_seconds")
        if type(delay) is not int:
            raise ValueError("The start offset must be a whole number of seconds.")
        if "duration_seconds" in args and (type(duration) is not int or duration <= 0):
            raise ValueError("The reply duration must be a positive whole number of seconds.")
        start = sent + delay
        end = start + duration if duration is not None else None
    else:
        zone = _zone(timezone)
        start = (_local_timestamp(args["starts_at_local"], zone) if "starts_at_local" in args
                 else args.get("_command_sent_at") or int(time.time()))
        end = _local_timestamp(args["ends_at_local"], zone) if "ends_at_local" in args else None
        if end is not None and end <= start:
            raise ValueError("The end time must be after the start time.")
    return {"starts_at": start, "ends_at": end}


def is_scheduled(window, stamp):
    if type(stamp) not in (int, float) or not math.isfinite(stamp):
        return False
    weekly = window.get("weekly")
    if weekly is None:
        end = window["ends_at"]
        return stamp >= window["starts_at"] and (end is None or stamp < end)
    local = datetime.fromtimestamp(stamp, _zone(weekly["timezone"]))
    clock, day = local.strftime("%H:%M"), local.isoweekday()
    days = weekly["weekdays"]
    start, end = weekly["start_time"], weekly["end_time"]
    if start < end:
        return day in days and start <= clock < end
    yesterday = (day - 2) % 7 + 1
    return (day in days and clock >= start) or (yesterday in days and clock < end)
