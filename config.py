import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    SECRET_KEY = os.environ.get('SECRET_KEY') or 'stadi-soka-secret-key-2026'
    SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL') or 'sqlite:///stadi_soka.db'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # M-Pesa Configuration
    MPESA_CONSUMER_KEY = os.environ.get('MPESA_CONSUMER_KEY', 'sandbox_key')
    MPESA_CONSUMER_SECRET = os.environ.get('MPESA_CONSUMER_SECRET', 'sandbox_secret')
    MPESA_SHORTCODE = os.environ.get('MPESA_SHORTCODE', '174379')
    MPESA_PASSKEY = os.environ.get('MPESA_PASSKEY', 'sandbox_passkey')
    MPESA_CALLBACK_URL = os.environ.get('MPESA_CALLBACK_URL', 'https://your-domain.com/mpesa/callback')
    
    # Platform Settings
    BUYBACK_THRESHOLD = 0.80  # 80% sell-through required
    BUYBACK_CAP = 0.15  # 15% inventory cap
    MAX_BUYBACKS_PER_USER = 2
    WITHDRAWAL_FEE_PERCENT = 2
    RESALE_PREMIUM = 1.10  # 110% of original price
    SEAT_HOLD_MINUTES = 10