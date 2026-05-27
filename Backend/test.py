import traceback
try:
    from main import startup_event
    startup_event()
except Exception as e:
    traceback.print_exc()
