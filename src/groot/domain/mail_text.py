"""Making a whole message fit to read: what its sender hid is taken out, what it quotes
from earlier ones is told apart, and a code to sign in with never gets through.

Mail is written by anyone. What comes out of here is still other people's text.
"""

import re

from groot.domain.text import LINK_REMOVED, unlinked, visible

CODE_HIDDEN = "[code hidden]"

# A code to sign in or confirm something with, in the languages such mail comes in.
_CODE_TALK = (
    r"(?:verification|security|authentication|authori[sz]ation|one[- ]?time|sign[- ]?in|"
    r"log[- ]?in|activation)[- ](?:pass[- ]?)?(?:code|pin|password)s?|"
    r"one[- ]?time passcodes?|otps?|passcodes?|2fa|two[- ]factor|"
    r"(?:\d|four|five|six|eight)[- ]digits? (?:code|pin|number)|"
    r"(?:single[- ]use|temporary|magic|access) (?:code|pin|password)"
)
# Its words may be on two lines, or in two cells of a table.
_ANY_SPACE = (("[- ]?", r"(?:-|\s{1,3})?"), ("[- ]", r"(?:-|\s{1,3})"), (" ", r"\s{1,3}"))
CODE_TALK_ABROAD = (
    r"c[óo]digo de (?:verificaci[óo]n|verifica[çc][ãa]o|seguridad|seguran[çc]a|acceso|acesso)|"
    r"code de (?:v[ée]rification|s[ée]curit[ée]|connexion|confirmation)|"
    r"codice di (?:verifica|sicurezza|accesso)|"
    r"(?:best[äa]tigungs|sicherheits|verifizierungs|anmelde|einmal)-?(?:code|passwort)|"
    r"(?:verificatie|beveiligings)code|ओटीपी|सत्यापन कोड|验证码|認証コード|確認コード"
)


def _over_lines(words: str) -> str:
    for space, any_space in _ANY_SPACE:
        words = words.replace(space, any_space)
    return words


# "Use code 482913 to log in", "To sign in to your account, enter this code". What one shops
# or books with is no such code, and neither is what programmers write.
_OTHER_CODES = (
    "booking|reservation|confirmation|reference|order|tracking|promo|discount|coupon|voucher|"
    "referral|invite|area|zip|postal|pin|post|country|dial|dress|qr|flight|airport|product|"
    "course|meeting|error"
)
_THIS_CODE = (
    # One to confirm something with may well be one to sign in with, when that is said.
    "".join(rf"(?<!{kind} )" for kind in _OTHER_CODES.split("|") if kind != "confirmation")
    + r"\bcode\b(?!\s(?:review|base|branch|changes?|freeze|path|owners?|in)\b)"
)
_SIGNING_IN = (
    r"(?:(?:sign|log)(?:ged|ging|ed|ing)?[- ]?(?:in|on)(?:to)?\b|authenticate\b|"
    r"(?:verify|confirm)(?:ing)?\s(?:(?:your|this)\s(?:\w+\s)?"
    r"(?:e-?mail|address|account|identity|phone|number|device|login)\b|(?:that\s)?it['\u2019]s\syou\b)|"
    r"(?:reset|change)\syour\spassword\b)"
)
_TO_SIGN_IN = (
    rf"\b(?:use|enter|type|copy|paste|with|here\sis|here['\u2019]s|this|following)\b[^.!?]{{0,40}}?"
    rf"{_THIS_CODE}[^.!?]{{0,60}}?\b(?:to|for|when)\s(?:\w+\s){{0,2}}?{_SIGNING_IN}"
    rf"|\b(?:to|when)\s(?:\w+\s){{0,2}}?{_SIGNING_IN}[^.!?]{{0,80}}?{_THIS_CODE}"
    rf"|{_THIS_CODE}[^.!?]{{0,40}}?\b(?:use|enter|type|copy|paste)\b[^.!?]{{0,80}}?{_SIGNING_IN}"
)
_TALK = re.compile(
    rf"(?<!\w)(?:{_over_lines(f'{_CODE_TALK}|{CODE_TALK_ABROAD}')})(?!\w)|{_TO_SIGN_IN}",
    re.IGNORECASE,
)
# "482913 is your Instagram code", "Your Uber code is 4821", "Here is your code:" and the code
# under it. Capitals count, or "your code works" would be one.
_WHOSE = rf"(?:(?!{_OTHER_CODES})[\w.&'\u2019-]+ ){{0,3}}"
# "Use 482913 to sign in", "Sign in with 482913".
_USED = re.compile(
    rf"(?P<before>\b(?:use|enter|type|with)\s)\d{{3}}[ -]?\d{{1,5}}"
    rf"(?=\s(?:to|when)\s(?:\w+\s){{0,2}}?{_SIGNING_IN})"
    rf"|(?P<signing>{_SIGNING_IN}\s(?:with|using)\s)\d{{3}}[ -]?\d{{1,5}}(?![\w/-])",
    re.IGNORECASE,
)
_YOUR_CODE = re.compile(
    rf"(?<![\w.,/-])\d{{4,8}}(?=(?i:\s{{1,4}}is your {_WHOSE}code\b))"
    rf"|(?<=(?i:\byour ))(?P<words>(?i:{_WHOSE}(?:code|pin)(?:\sis)?:?)\s{{1,4}})"
    r"(?:\d{4,8}|\d{3}[ -]\d{3}|[A-Z0-9]{5,10}|[A-Z0-9]{3,4}-[A-Z0-9]{3,4})(?![\w/-])"
)
# One of letters alone, where it is told: "code is ABCDEF", or on a line of its own.
_LETTERS = re.compile(
    r"(?P<before>(?i:\bis|:)\s{1,4}|^)[A-Z]{4,10}(?:-[A-Z]{3,10})?(?=[.,;!]?(?:\s|$))", re.MULTILINE
)
# A password somebody was given: `password: xK9$fQ2a`. One with no digit could be any word.
_PASSWORD = re.compile(
    r"(?P<before>\bpassword(?:\sis)?:?\s{1,4})(?=\S{0,40}\d)\S{6,40}", re.IGNORECASE
)
# What such a code looks like: "482913", "482 913", "4 8 2 9 1 3", "G-482913", "K7QX2M".
_CODE = re.compile(
    r"(?<![\w@/.-])(?:\d{3}[ -]\d{3}|\d(?: \d){3,7}|"
    r"(?=[A-Za-z-]*\d)[A-Za-z0-9][A-Za-z0-9-]{2,10}[A-Za-z0-9])(?![\w@/-])"
)
# How far from those words it is looked for.
_BEFORE = 60
_AFTER = 160

# The same address once more, after the words or the address it belongs to.
_TWICE = re.compile(r" ?<(?:https?|mailto|tel|ftp):[^<>\s]*>", re.IGNORECASE)
_PICTURE = re.compile(r"\[(?:image|cid|bild|imagen?):[^\[\]\n]*\]", re.IGNORECASE)
_REMOVED = re.compile(rf"{re.escape(LINK_REMOVED)}(?:[\s|·•,-]*{re.escape(LINK_REMOVED)})+")
_GAP = re.compile(r"\n{3,}")
_SPACES = re.compile(r" {2,}")
_AROUND_TAB = re.compile(r" ?\t ?")

_FROM = r"(?:from|von|de|da|van|från|fra|od|от|发件人|差出人)"
_SENT = (
    r"(?:sent|date|gesendet|datum|envoy[ée]|enviado|inviato|data|verzonden|skickat|sendt|дата|"
    r"发送时间|送信日時)"
)
_HEADER = re.compile(rf"{_FROM}\s?[:\uff1a]\s*\S", re.IGNORECASE)
_SENT_LINE = re.compile(rf"{_SENT}\s?[:\uff1a]\s*\S", re.IGNORECASE)
_ORIGINAL = re.compile(
    r"[-_=]{2,}\s*(?:original message|original appointment|urspr[üu]ngliche nachricht|"
    r"message d['\u2019]origine|mensaje original|mensagem original|messaggio originale|"
    r"oorspronkelijk bericht|ursprungligt meddelande)\s*[-_=]{2,}",
    re.IGNORECASE,
)
_WROTE = re.compile(
    r"(?:\bwrote|\bschrieb|\ba [ée]crit|\bescribi[óo]|\bescreveu|\bha scritto|\bschreef|"
    r"\bskrev|написал\w*|ने लिखा|写道|のメッセージ|님이 작성)\s?[:\uff1a]\s*$",
    re.IGNORECASE,
)
# How its first line begins: "On Tue", "Am 8.12.", "8 дек.".
_OPENS = re.compile(r"\W*(?:\d|(?:on|am|le|el|il|em|op|den|på|в|w dniu|dne)\b)", re.IGNORECASE)
_FORWARD = re.compile(
    r"(?:[-_=]{2,}\s*(?:forwarded message|weitergeleitete nachricht|message transf[ée]r[ée]|"
    r"mensaje reenviado|mensagem encaminhada|messaggio inoltrato|doorgestuurd bericht)"
    r"|begin forwarded message)",
    re.IGNORECASE,
)
_FORWARDED_SUBJECT = re.compile(r"\s*(?:fwd?|wg|tr|rv|enc|i)\s*:", re.IGNORECASE)
_PREFIX = re.compile(r"\s*(?:re|aw|sv|antw|ref|res|ris|fwd?|wg|tr|rv|enc)\s*(?:\[\d+\])?\s*:", re.I)
# An attribution may be broken over this many lines, and an Outlook header has its
# date at most this far under the name.
_LINES = 3


def readable(text: str) -> str:
    """A message's text, or an attachment's, without links, hidden characters and codes. Its
    tabs stay: they are what keeps the cells of a table in their columns."""
    text = _PICTURE.sub("", _TWICE.sub("", visible(text)))
    text = _AROUND_TAB.sub("\t", _SPACES.sub(" ", unlinked(text)))
    text = _REMOVED.sub(LINK_REMOVED, text)
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return hide_codes(_GAP.sub("\n\n", text).strip(" \n"))


def hide_codes(text: str) -> str:
    """The text without any code to sign in with, which is never anybody's business but
    the user's."""
    done, parts = 0, list[str]()
    for talk in _TALK.finditer(text):
        start = max(done, talk.start() - _BEFORE)
        end = max(start, min(len(text), talk.end() + _AFTER))
        # Never in the middle of a word: half a code would be left.
        while start > done and not text[start - 1].isspace():
            start -= 1
        while end < len(text) and not text[end].isspace():
            end += 1
        near = _LETTERS.sub(rf"\g<before>{CODE_HIDDEN}", text[start:end])
        parts += text[done:start], _CODE.sub(CODE_HIDDEN, near)
        done = end
    text = "".join(parts) + text[done:]
    text = _USED.sub(lambda found: f"{found['before'] or found['signing']}{CODE_HIDDEN}", text)
    text = _PASSWORD.sub(rf"\g<before>{CODE_HIDDEN}", text)
    return _YOUR_CODE.sub(lambda found: f"{found['words'] or ''}{CODE_HIDDEN}", text)


def without_trail(text: str, subject: str = "") -> str:
    """What the sender wrote themselves: the earlier messages a reply carries under it are
    left out. What was forwarded is what the message is about, so it stays."""
    if _FORWARDED_SUBJECT.match(subject):
        return text
    lines = text.split("\n")
    cut = _quoted_from(lines)
    for at in range(cut):
        line = lines[at].strip(" \t*>")
        if _FORWARD.match(line):
            return text
        if _ORIGINAL.match(line) or _is_header(lines, at):
            cut = at
            break
        if (start := _attribution(lines, at)) is not None:
            cut = start
            break
    own = "\n".join(lines[:cut]).rstrip()
    # Nothing of their own: what they quote is all there is.
    return own if own.strip() else text


def _quoted_from(lines: list[str]) -> int:
    """Where the quoted lines at the end begin, with who wrote them. Quotes with answers
    between them stay: the answers mean nothing without."""
    at = len(lines)
    while at and (not lines[at - 1].strip() or lines[at - 1].lstrip().startswith(">")):
        at -= 1
    if not any(line.strip() for line in lines[at:]):
        return len(lines)
    for lines_up in range(1, _LINES + 1):
        above = at - lines_up
        if above < 0 or not lines[above].strip():
            break
        said = " ".join(lines[above:at]).strip()
        if said.endswith((":", "\uff1a")) and any(char.isdigit() for char in said):
            return above
    return at


def _is_header(lines: list[str], at: int) -> bool:
    """Whether Outlook's "From: … Sent: …" starts here."""
    if not _HEADER.match(lines[at].strip(" \t*>")):
        return False
    below = (line.strip(" \t*>") for line in lines[at + 1 : at + 1 + _LINES])
    return any(_SENT_LINE.match(line) for line in below)


def _attribution(lines: list[str], end: int) -> int | None:
    """Where the "On Tue, 9 Dec 2026, Ariel wrote:" begins that ends with this line, perhaps
    some lines up. What stands right above it is the sender's own."""
    if not lines[end].strip():
        return None
    nearest, said = None, ""
    for start in range(end, max(end - _LINES, -1), -1):
        line = lines[start].strip()
        said = f"{line} {said}".strip()
        # "As Ariel wrote:" in the middle of a text names no day.
        if not line or (start < end - 1 and not _WROTE.search(said)):
            break
        if not _WROTE.search(said) or not any(char.isdigit() for char in said):
            continue
        if _OPENS.match(line):
            return start
        nearest = start if nearest is None else nearest
    return nearest


def bare_subject(subject: str) -> str:
    """The subject without "Re:" and "Fwd:", to tell whether two are one conversation."""
    while found := _PREFIX.match(subject):
        subject = subject[found.end() :]
    return " ".join(subject.split()).casefold()
