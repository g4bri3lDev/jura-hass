"""Constants for the JURA integration."""

from datetime import timedelta
from typing import Final

DOMAIN: Final = "jura"

CONF_ARTICLE_NUMBER: Final = "article_number"

NAME_PREFIX: Final = "TT214H"

# The longest gap between adverts measured on a machine that is on was 19 seconds.
PRESENCE_TIMEOUT: Final = timedelta(seconds=90)

STATUS_INTERVAL: Final = timedelta(seconds=60)
STATISTICS_INTERVAL: Final = timedelta(minutes=15)
