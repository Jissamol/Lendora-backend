import re

from django.core.exceptions import ValidationError


PRIVATE_LOCATION_PATTERNS = (
    re.compile(r'^\s*\d{1,5}\s+'),
    re.compile(r'^\s*\d+[A-Za-z]?(?:[-/]\d+)?\s+.{1,60}\b(?:street|st|road|rd|avenue|ave|lane|ln|drive|dr|boulevard|blvd|court|ct)\b', re.IGNORECASE),
    re.compile(r'\b(?:apartment|apt\.?|unit|flat|suite|house|building|door|floor)\s*(?:number|no\.?|#)?\s*\w+', re.IGNORECASE),
    re.compile(r'\b\d{5,6}\b'),
)


def validate_approximate_location(value):
    location = value.strip()
    if any(pattern.search(location) for pattern in PRIVATE_LOCATION_PATTERNS):
        raise ValidationError(
            'Enter an approximate neighborhood or town only, not a street address or postal code.'
        )
