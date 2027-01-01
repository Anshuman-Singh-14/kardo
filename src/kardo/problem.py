class Cant(Exception):
    """Something can't be done. The text tells the user why, and what to do about it."""


class Declined(Cant):
    """You said no. That isn't a mistake."""


class Unknown(Cant):
    """kardo can't do this yet, but a new skill might."""


class Broken(Cant):
    """A skill failed."""

    def __init__(self, text: str, skill: str):
        super().__init__(text)
        self.skill = skill
