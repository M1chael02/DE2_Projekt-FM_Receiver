# Configuration file for the Sphinx documentation builder.
#
# For the full list of built-in configuration values, see the documentation:
# https://www.sphinx-doc.org/en/master/usage/configuration.html

import os
import sys
import time

# Add repository root and 'src' folder so Sphinx can find your .py modules
sys.path.insert(0, os.path.abspath('..'))
sys.path.insert(0, os.path.abspath('../src'))

# Add MicroPython-specific functions to standard 'time' module so Sphinx can import modules
for _func in ('ticks_ms', 'ticks_diff', 'ticks_add', 'sleep_ms'):
    if not hasattr(time, _func):
        setattr(time, _func, lambda *args, **kwargs: 0)

# -- Project information -----------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#project-information

project = 'FM_Receiver'
copyright = '2026, Hostasek, Jurca, Kanovsky'
author = 'Hostasek, Jurca, Kanovsky'
release = '1.0'

# -- General configuration ---------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#general-configuration

extensions = [
    'sphinx.ext.autodoc',   # Extracts docstrings from your classes and methods
    'sphinx.ext.viewcode',  # Adds links to view the highlighted source code
]

# Mock MicroPython modules that do not exist in standard desktop Python
autodoc_mock_imports = [
    'machine',
    'utime',
    'uasyncio',
    'network',
    'framebuf',
    'neopixel',
]

# Include both class docstring and __init__ docstring in the documentation
autoclass_content = 'both'

templates_path = ['_templates']
exclude_patterns = ['_build', 'Thumbs.db', '.DS_Store']

language = 'en'

# -- Options for HTML output -------------------------------------------------
# https://www.sphinx-doc.org/en/master/usage/configuration.html#options-for-html-output

html_theme = 'sphinx_rtd_theme'
html_static_path = ['_static']