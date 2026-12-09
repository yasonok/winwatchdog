"""Start the watchdog: python run_watchdog.py --config services.json"""
import sys

from winwatchdog.watchdog import main

if __name__ == "__main__":
    sys.exit(main())
