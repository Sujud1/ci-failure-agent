from datetime import datetime, timedelta


def next_run(last: datetime, every_minutes: int) -> datetime:
    if every_minutes <= 0:
        raise ValueError("interval must be positive")
    return last + timedelta(minutes=every_minutes)


def runs_between(start: datetime, end: datetime, every_minutes: int) -> int:
    count, t = 0, start
    while (t := next_run(t, every_minutes)) <= end:
        count += 1
    return count
