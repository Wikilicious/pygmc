Troubleshooting
===============


Errors or Nonsensical Values
----------------------------

Symptoms:

-  pygmc raises an error while reading a reply e.g.

   -  ``struct.error: unpack requires a buffer of 2 bytes``
   -  ``ValueError: could not convert string to float``
   -  ``ValueError: invalid literal for int() with base 10``

-  Or returns values that make no sense e.g.

   -  ``get_version()`` prints blank, or is full of ``\x00``
   -  ``get_cpm()`` doesn't match the CPM on the GMC's screen
   -  ``get_serial()`` changes from one call to the next

The bytes pygmc read aren't (only) the reply it asked for. Most often, because the GMC
has heartbeat ON. With heartbeat ON, the GMC writes its CPS (counts per second) to the
USB buffer every second, without being asked. Those bytes get read as part of the reply
to the next command. Heartbeat can be left ON e.g. by a program stopped in the middle of
``heartbeat_live``, or by other software.

The fix: turn heartbeat OFF with :meth:`~pygmc.devices.BaseDevice.heartbeat_off`, once,
right after connecting.

.. code-block:: python

    import pygmc

    gc = pygmc.connect()
    gc.heartbeat_off()

    cpm = gc.get_cpm()
    print(cpm)

``heartbeat_off()`` sends ``<HEARTBEAT0>>``, waits 0.5s for the GMC to handle it, then
empties the buffers. That also throws away any bytes left over from an earlier reply.

.. note::

   pygmc used to turn heartbeat OFF every time it initialized a device. It no longer
   does, so initializing a device doesn't send the GMC anything.


Still Not Working?
------------------

Turn on debug logging to see every command pygmc sends and the raw response.

.. code-block:: python

    import logging

    logging.basicConfig(level=logging.DEBUG)

An empty response, ``response=b''``, means the GMC didn't answer. ``struct.error``
usually comes from a reply that's too short, like this one. Check the USB cable & port,
and see :doc:`knownissues`.

Still stuck? Please open an issue with the debug log:
https://github.com/Wikilicious/pygmc/issues
