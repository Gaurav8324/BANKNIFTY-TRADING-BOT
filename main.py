#!/usr/bin/env python3
import logging
import time

import schedule

from src.bot import BankNiftyBot
from src.config import SCAN_INTERVAL
from src.notifier import WhatsAppNotifier

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


def main():
    logger.info("Starting BANKNIFTY Trading Bot...")
    notifier = WhatsAppNotifier()
    bot = BankNiftyBot(notifier=notifier)

    schedule.every(SCAN_INTERVAL).seconds.do(bot.scan)

    # Run once immediately on startup
    bot.scan()

    while True:
        schedule.run_pending()
        time.sleep(1)


if __name__ == "__main__":
    main()
