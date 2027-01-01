class Cant(Exception):
    """Something can't be done. The text tells the user why, and what to do about it."""


class Declined(Cant):
    """You said no. That isn't a mistake."""
