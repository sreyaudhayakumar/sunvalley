# notifications/firebase.py
"""
Firebase app init.

The service-account key file is found in this order:
  1. settings.FIREBASE_CREDENTIALS_PATH (set it from the FIREBASE_CREDENTIALS_PATH env var), if it is set;
  2. BASE_DIR/firebase/<DEFAULT_KEY_FILE> (same file as before).
The old code joined the path with a Windows backslash ("firebase\\..."), which on a Linux
server is a file name with a backslash in it, so Firebase never started there.
"""
import os

import firebase_admin
from firebase_admin import credentials
from django.conf import settings

DEFAULT_KEY_FILE = "simplifyagri-farm-firebase-adminsdk-fbsvc-764440f615.json"


def firebase_credentials_path():
    configured = getattr(settings, "FIREBASE_CREDENTIALS_PATH", None)
    if configured:
        return str(configured)
    return os.path.join(str(settings.BASE_DIR), "firebase", DEFAULT_KEY_FILE)


def init_firebase():
    if not firebase_admin._apps:
        cred = credentials.Certificate(firebase_credentials_path())
        firebase_admin.initialize_app(cred)
