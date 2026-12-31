Configuration
=============

``ConfigManager`` keeps the original configuration and a working copy.
Edits to ``cfg.entries`` stay in memory.

Quick start
-----------

With a meter connected, use its firmware version to pick a likely layout.
``device.get_config()`` returns a dictionary, so read the complete ``GETCFG``
reply directly for ``ConfigManager``.

.. code-block:: python

   import pygmc
   from pygmc.config import ConfigManager, get_config_spec

   device = pygmc.connect()
   version = device.get_version()
   spec = get_config_spec(version)
   if spec is None:
       raise ValueError(f"Unknown layout for {version!r}")

   device.connection.reset_buffers()
   raw = device.connection.get_exact(b"<GETCFG>>", size=spec.size)
   cfg = ConfigManager(spec, raw)
   print(cfg.spec.layout_id, cfg.entries.power.value)

Keep real replies private. They may contain Wi-Fi credentials.
To try an edit without a meter, use a synthetic reply.

>>> from pygmc.config import BaseConfigSpec, ConfigManager, ConfigW64
>>> cfg = ConfigManager(ConfigW64, bytes(512))
>>> speaker = cfg.entries.speaker
>>> speaker.value = True
>>> cfg.get_changes()
{'speaker': (False, True)}
>>> cfg.reset()
>>> speaker.value
False

Choosing a layout
-----------------

``get_config_spec()`` estimates the layout from ``GETVER`` and returns ``None``
for an unknown version. The cutoffs are tentative. ``(+)`` includes models
with and without the plus sign. A model tag takes priority over the revision.

.. csv-table::
   :header: "Layout", "GMC model", "Revision or model tag", "Bytes"

   ``ConfigL``, "300, 300E(+), SE", Any, 256
   ``ConfigL``, 320(+), Before 5.00 or V3/V4 tag, 256
   ``ConfigS1``, "300S, 320S", Before 1.09, 256
   ``ConfigS2``, "300S, 320S", From 1.09, 256
   ``ConfigV5``, 320(+), From 5.00, 256
   ``ConfigV5``, "320(+), 320S(+)", V5 tag, 256
   ``ConfigW32``, "500(+), 600(+)", Before 2.00, 512
   ``ConfigW64``, "500(+), 600(+)", 2.00 ≤ Re < 2.44, 512
   ``ConfigW6``, "500(+), 600(+)", From 2.44, 512
   ``ConfigC6``, 800, Any, 512

The tests include recorded replies for L, S2, W64 and C6. Keep the version
with a saved reply. Several layouts share a size, and a wrong layout can
expose private bytes as ordinary text.

How the manager and layout fit together
----------------------------------------

The layout classes inherit from ``BaseConfigSpec``. For example, ``Config500``
defines the speaker setting once and all three of its layouts inherit it.

.. code-block:: text

   BaseConfigSpec
   ├── Config300
   │   ├── ConfigL
   │   ├── ConfigS1
   │   ├── ConfigS2
   │   └── ConfigV5
   ├── Config500
   │   ├── ConfigW32
   │   ├── ConfigW64
   │   └── ConfigW6
   └── ConfigC6

``ConfigManager`` uses **composition**. It creates an instance of the
selected layout and stores it in ``cfg.entries``. The manager tracks changes,
validates edits and prepares writes. The device handles communication.

>>> issubclass(ConfigManager, BaseConfigSpec)
False
>>> issubclass(ConfigW64, BaseConfigSpec)
True
>>> cfg.spec is ConfigW64
True
>>> isinstance(cfg.entries, ConfigW64)
True

Type hints and tab completion
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

The manager also refers to ``BaseConfigSpec`` in its type hints.

.. code-block:: python

   _Spec = TypeVar("_Spec", bound=BaseConfigSpec)

   class ConfigManager(Generic[_Spec]):
       entries: _Spec

The bound tells a type checker that ``_Spec`` can be ``BaseConfigSpec`` or a
subclass. When you pass ``ConfigW64`` directly, an editor can infer the
manager's type as ``ConfigManager[ConfigW64]`` and suggest ``ConfigW64``
settings on ``cfg.entries``.

In IPython, try ``cfg.entries.<TAB>`` with either approach. The layout's
``__dir__()`` lists the setting names without reading their values.
On individual entries, ``dir()`` lists ``raw_value`` for public settings
and omits it for private settings such as ``password``.

How a layout is built
~~~~~~~~~~~~~~~~~~~~~

When Python creates a layout class, ``BaseConfigSpec.__init_subclass__()``
collects its ``BaseConfigEntry`` definitions, including inherited settings.
A subclass can override a setting with another entry. The layout rejects
overlapping fields, fields extending past its size and ordinary attributes
that hide inherited entries.

This happens once per class, usually at import time. The result is a
read-only mapping called ``definitions``, ordered by byte offset. You can
inspect it before reading any bytes from a meter.

>>> ConfigW64.definitions["speaker"] is ConfigW64.speaker
True
>>> ConfigW64.speaker.index, ConfigW64.speaker.size
(2, 1)

How an entry gets its value
---------------------------

The manager creates one working ``bytearray`` and passes it to the layout's
``__init__()``. The layout checks the buffer type and size, keeps a reference
to that same buffer and starts with an empty cache of bound entries.

Each setting is a Python **descriptor**. Its ``__get__()`` method gives you
the shared definition when accessed through the class. Through an instance,
it creates a ``BoundConfigEntry`` on first access and reuses it thereafter.
The bound entry reads the current bytes each time you ask for a value.

.. list-table::
   :header-rows: 1

   * - Expression
     - Result for this example
   * - ``cfg.spec.speaker``
     - The shared ``ConfigEntryBool`` definition
   * - ``cfg.entries.speaker``
     - A ``BoundConfigEntry`` for this manager's working copy
   * - ``speaker.definition``
     - The same definition as ``cfg.spec.speaker``
   * - ``speaker.value``
     - The decoded Python value, ``False``
   * - ``speaker.raw_value``
     - The stored integer, ``0``

Assign to ``speaker.value`` to edit the setting. The layout's ``__setattr__()``
rejects misspelled names, and the descriptor rejects attempts to replace
the entry itself. The layout's ``__delattr__()`` prevents deleting entries.

One layout, two meters
~~~~~~~~~~~~~~~~~~~~~~

Two managers can share the same field definitions. Each has its own bound
entries and working copy, so changing one meter's settings leaves the
other's untouched.

>>> other = ConfigManager(ConfigW64, bytes(512))
>>> cfg.spec is other.spec
True
>>> speaker.definition is other.entries.speaker.definition
True
>>> speaker is other.entries.speaker
False
>>> speaker.value = True
>>> speaker.value, other.entries.speaker.value
(True, False)

Both ``reset()`` and ``replace_config_bytes()`` update the working buffer in
place. A reference like ``speaker`` stays connected to its manager even when
you accept a fresh reply as the new baseline.

>>> cfg.replace_config_bytes(bytes(512))
>>> speaker is cfg.entries.speaker
True
>>> speaker.value, cfg.has_changes()
(False, False)

Handling an unfamiliar setting
------------------------------

When firmware stores an unknown enum code, the entry keeps the code in
``raw_value``. Its decoded ``value`` is ``None`` and ``problem`` explains why.
You can still inspect and edit other settings.

>>> from pygmc.config import ConfigManager, ConfigW64
>>> image = bytearray(ConfigW64.size)
>>> image[ConfigW64.threshold_mode.index] = 3  # Unknown unit on this layout
>>> cfg = ConfigManager(ConfigW64, image)
>>> mode = cfg.entries.threshold_mode
>>> mode.raw_value, mode.value, mode.is_valid
(3, None, False)
>>> cfg.validate() == [mode.problem]
True
>>> cfg.entries.speaker.value = True
>>> cfg.validate_changes()
[]
>>> cfg.get_changes()
{'speaker': (False, True)}

Private settings such as Wi-Fi passwords hide their values and refuse
raw access. The complete binary images still contain these bytes.

Saved date and time components
------------------------------

GQ lists six consecutive bytes in its
`S-series field list <https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=10116>`_
(replies #19, #20 and #22). The
`500/600 and 320 V5 layouts <https://www.gqelectronicsllc.com/forum/topic.asp?TOPIC_ID=4948>`_
also reserve six bytes (replies #17 and #22). Use ``device.get_datetime()``
for the live clock.

On layouts that expose these bytes, each entry is a read-only integer
from 0 to 255. PyGMC returns the year as stored and preserves all six
values even when they don't form a calendar date.

>>> from pygmc.config import ConfigS1
>>> image = bytearray(ConfigS1.size)
>>> image[70:76] = bytes([23, 3, 7, 10, 54, 255])
>>> entries = ConfigManager(ConfigS1, image).entries
>>> entries.saved_year.value, entries.saved_month.value, entries.saved_day.value
(23, 3, 7)
>>> entries.saved_hour.value, entries.saved_minute.value, entries.saved_second.value
(10, 54, 255)

The GMC-300S Re 1.03 example in reply #20 uses 23 for 2023 at byte 70.
On Re 1.14 the proposed offsets 72–77 are tentative. A successful
``validate()`` only confirms that these entries hold unsigned bytes.

Preparing edits for a write
---------------------------

.. automethod:: pygmc.config.ConfigManager.prepare_write

The caller checks the device identity and firmware before supplying the
fresh reply. Use ``validate_changes()`` to check pending edits against the
layout or ``validate()`` to inspect all defined settings. These checks do
not establish whether a firmware revision supports writing the configuration.

Suppose you turn on the speaker in PyGMC while someone turns on the alarm
on the meter. Both changes survive, and only the speaker needs writing.

>>> from pygmc.config import ConfigManager, ConfigS2
>>> cfg = ConfigManager(ConfigS2, bytes(256))  # Synthetic example
>>> cfg.entries.speaker.value = True
>>> fresh = bytearray(256)
>>> fresh[1] = 1  # Alarm enabled on the meter
>>> prepared = cfg.prepare_write(fresh)
>>> prepared.entries.alarm.value
True
>>> prepared.get_changes()
{'speaker': (False, True)}

PyGMC compares each edited setting as a whole. If the meter changed one
byte of a calibration value and you changed the other, the exception names
the conflicting setting. Your pending edits remain available for review.

When does a change need an erase?
---------------------------------

.. automethod:: pygmc.config.ConfigManager.requires_erase

As described in `Infineon's NOR flash FAQ <https://community.infineon.com/t5/Knowledge-Base-Articles/NOR-Flash-FAQs/ta-p/255345>`_,
programming can clear individual bits (``1 → 0``). Restoring a cleared bit
(``0 → 1``) requires erasing the block that contains it. PyGMC uses this
rule to predict when an erase is needed. The meter's memory type is unconfirmed.

In this GMC-300S example, ``calibration_cpm_1`` occupies two bytes.
PyGMC compares each edit with the same stored value of 10 CPM (``0x000A``).
The high byte stays ``0x00``, so the comments show only the low byte.

>>> from pygmc.config import ConfigManager, ConfigS2
>>> image = bytearray(256)  # Synthetic GMC-300S example
>>> image[8:10] = (10).to_bytes(2, "big")
>>> cfg = ConfigManager(ConfigS2, image)
>>> cpm = cfg.entries.calibration_cpm_1
>>> cpm.value = 8   # 00001010 -> 00001000  clears bit 1
>>> cfg.requires_erase()
False
>>> cpm.value = 11  # 00001010 -> 00001011  sets bit 0
>>> cfg.requires_erase()
True
>>> cpm.value = 9   # 00001010 -> 00001001  clears bit 1, sets bit 0
>>> cfg.requires_erase()
True

Even though 9 is less than 10, setting the lowest bit triggers the erase
check. The same rule applies to the alarm flag. Turning the alarm off
clears its bit. Once the meter has stored that change, turning it back on
with ``WCFG`` sets the bit again. Use ``cfg.has_changes()`` to distinguish
edits that only clear bits from an unchanged configuration.

``ECFG`` erases the **entire configuration**. Preserve the complete edited
image, including unknown bytes, for the rewrite. Even if ``WCFG`` acknowledges
the command with ``0xAA``, verify the result with a fresh ``GETCFG`` before
using ``cfg.replace_config_bytes(readback)`` to accept a new baseline.

API reference
-------------

.. py:module:: pygmc.config

.. autofunction:: get_config_spec

.. autoclass:: ConfigManager
   :members:
   :exclude-members: prepare_write, requires_erase
   :member-order: bysource

   See also :meth:`~pygmc.config.ConfigManager.prepare_write` and
   :meth:`~pygmc.config.ConfigManager.requires_erase`.

.. autoclass:: BoundConfigEntry
   :members: value, raw_value, definition, writable, is_private, is_valid, problem

Layout definitions
~~~~~~~~~~~~~~~~~~

.. autoclass:: BaseConfigSpec

.. autoclass:: BaseConfigEntry

.. autoclass:: ConfigEntryRange

.. autoclass:: ConfigEntryEnum

.. autoclass:: ConfigEntryBool

.. autoclass:: ConfigEntrySPIAddress

.. autoclass:: ConfigEntryText

.. autoclass:: ConfigEntryTextUnwise

   Private text stays read-only even if the layout specifies ``writable=True``.
