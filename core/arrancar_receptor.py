"""
Arranca el receptor TCP de CCA.

Uso:
    python arrancar_receptor.py
"""
import os
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "core.settings")

import django
django.setup()

from receptor.views import main
main()
