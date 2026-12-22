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
RETRY_INTERVAL: Final = timedelta(seconds=60)

# Seconds for connecting and reading. After connecting, the machine needs about 9 seconds
# before it reports a valid status or takes commands. Reading all counts takes 10 to 20.
STATUS_TIMEOUT: Final = 45
STATISTICS_TIMEOUT: Final = 90
COMMAND_TIMEOUT: Final = 45

# Seconds between progress reads, for a drink to start, and for the whole drink
PROGRESS_INTERVAL: Final = 2
START_TIMEOUT: Final = 20
BREW_TIMEOUT: Final = 5 * 60
