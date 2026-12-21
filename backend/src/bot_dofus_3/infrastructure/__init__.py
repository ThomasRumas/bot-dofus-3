"""Infrastructure layer: adapters for every external boundary.

SQLite access, screen capture/OCR/pyautogui services, dofus-maps JSON loading and
logging. Adapters import the standard library, their own libraries, and the
application/domain ports only — never presentation. Concrete adapters are
instantiated in ``bootstrap.py`` only.
"""
