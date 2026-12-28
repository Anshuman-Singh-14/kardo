"""Is this a question for Google? Only asked when the model finds no action in the sentence."""

from kardo.windows import plain

ASKING = set(
    "kya kaisa kaise kaisi kab kahan kaha kidhar kyu kyun kyon kaun kon kitna kitne kitni konsa "
    "konsi kaunsa kaunsi what whats who whos when where why how which".split()
)
# "tu kaisa hai" is talk with kardo, and "mat" says what not to do.
NOT_FOR_GOOGLE = set(
    "tu tum aap tera teri tere tujhe tumhara tumhare aapka aapke ho haal mat dont don you your "
    "mujhe main mai".split()
)
CALLS = {"oye", "bhai", "yaar", "yar", "kardo", "hey", "arre", "are", "abe", "bro", "sun"}


def for_gemini(text: str) -> bool:
    """Anything with a few words, but not "pc band mat kar": that asks for nothing at all."""
    words = plain(text).split()
    return len(words) > 1 and not {"mat", "dont"} & set(words) and "don't" not in text.lower()


def question(text: str) -> str | None:
    """What to search for, or None if it isn't a question about the world."""
    words = text.strip(" ?.!").split()
    while words and plain(words[0]) in CALLS:
        words = words[1:]
    while words and plain(words[-1]) in CALLS:
        words = words[:-1]
    said = set(plain(" ".join(words)).split())
    if len(words) < 3 or not said & ASKING or said & NOT_FOR_GOOGLE:
        return None
    return " ".join(words)
