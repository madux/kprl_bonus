"""Small input checks. Each returns the clean value or records a message against the field."""
import re

EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
NAME = re.compile(r"^[^\W\d_]+(?:[ '\-][^\W\d_]+)*$", re.UNICODE)
NG_MOBILE = re.compile(r"^(70|80|81|90|91)\d{8}$")


def ng_phone(value):
    """'0803 123 4567', '803...', '+234803...' -> '+2348031234567', or None."""
    digits = re.sub(r"[\s\-().]", "", str(value or ""))
    for prefix in ("+234", "234"):
        if digits.startswith(prefix) and len(digits) > 10:
            digits = digits[len(prefix):]
            break
    if digits.startswith("0"):
        digits = digits[1:]
    return "+234" + digits if NG_MOBILE.match(digits) else None


class Form:
    def __init__(self, body):
        self.body = body
        self.errors = {}

    def text(self, key, required=False, minimum=0, maximum=200, label=None):
        value = self.body.get(key)
        value = value.strip() if isinstance(value, str) else ""
        label = label or key.replace("_", " ")
        if not value:
            if required:
                self.errors[key] = "Enter your %s." % label
            return ""
        if len(value) < minimum:
            self.errors[key] = "Use at least %s characters." % minimum
        elif len(value) > maximum:
            self.errors[key] = "Use no more than %s characters." % maximum
        return value

    def person_name(self, key, label):
        value = self.text(key, required=True, minimum=2, maximum=40, label=label)
        if value and key not in self.errors and not NAME.match(value):
            self.errors[key] = "Use letters, spaces, hyphens and apostrophes only."
        return value

    def email(self, key="email", required=True):
        value = self.text(key, required=required, maximum=120, label="email address").lower()
        if value and not EMAIL.match(value):
            self.errors[key] = "Enter a valid email address, like ada@example.com."
        return value

    def phone(self, key="phone", required=True):
        raw = self.text(key, required=required, label="phone number")
        if not raw:
            return ""
        value = ng_phone(raw)
        if not value:
            self.errors[key] = "Enter a valid Nigerian mobile number, like 0803 123 4567."
        return value or ""
