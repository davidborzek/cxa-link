"""Constants for cxa-link."""

DOMAIN = "cxa_link"
DEFAULT_PORT = 9696
DEFAULT_VOLUME_REPEAT = 1
CONF_VOLUME_REPEAT = "volume_repeat"
TIMEOUT = 5
# /events sends a ping every 15s; three missed pings mean the stream is dead
STREAM_READ_TIMEOUT = 45
RECONNECT_DELAYS = (1, 2, 5, 10)
# power-on is only confirmed after the amp has booted (~3 s)
OPTIMISTIC_TIMEOUT = 10
# --model value → device model shown in Home Assistant
MODEL_NAMES = {"cxa61": "CXA61", "cxa81": "CXA81"}
# options: display name per input id, input ids left out of the source list
CONF_SOURCE_NAMES = "source_names"
CONF_HIDDEN_SOURCES = "hidden_sources"
# media player attribute: the raw input id behind the displayed name, for
# automations that should survive a rename
ATTR_SOURCE_ID = "source_id"
