FM Receiver Documentation
=========================

Technical API documentation for the Raspberry Pi Pico W FM Radio Receiver project
(Si4703 FM/RDS tuner, Nokia 5110 PCD8544 display, and KY-040 rotary encoder).

Building Documentation Locally
------------------------------

1. Install required Python packages:

   .. code-block:: bash

      pip install -r docs/requirements.txt

2. Build the HTML documentation:

   .. code-block:: bash

      sphinx-build -b html docs docs/_build/html

3. Open ``docs/_build/html/index.html`` in your web browser.

Hardware Component Drivers
--------------------------

Rotary Encoder (``enkoder``)
^^^^^^^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: enkoder
   :members:
   :undoc-members:
   :show-inheritance:

Nokia 5110 LCD Display (``display``)
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: display
   :members:
   :undoc-members:
   :show-inheritance:

Si4703 FM & RDS Tuner (``fm_receiver``)
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: fm_receiver
   :members:
   :undoc-members:
   :show-inheritance:

Main Application
----------------

Application Entry Point (``main``)
^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^

.. automodule:: main
   :members:
   :undoc-members: