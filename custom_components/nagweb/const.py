"""Constants for the Nagios Web UI integration."""

from datetime import timedelta
import logging

DOMAIN = "nagweb"
LOGGER = logging.getLogger(__package__)

CONF_CA_PEM = "ca_pem"

DEFAULT_URL = "https://192.168.103.52/nagios4"
SCAN_INTERVAL = timedelta(seconds=30)

ROLE_OPERATOR = "operator"

HOST_STATES = ["up", "down", "unreachable", "pending"]
SERVICE_STATES = ["ok", "warning", "critical", "unknown", "pending"]

# The longest downtime the Nagios Web UI accepts, in minutes (a year).
DOWNTIME_MAX_MINUTES = 366 * 24 * 60

# Sent after every poll of any Nagios server (and when one is unloaded): the card's feed re-sends its data.
SIGNAL_UPDATE = f"{DOMAIN}_update"
# Where the card's JavaScript is served.
CARD_URL = "/nagweb/nagweb-card.js"
