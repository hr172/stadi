import requests
import json
import base64
from datetime import datetime

class MpesaIntegration:
    def __init__(self, consumer_key, consumer_secret, shortcode, passkey, callback_url):
        self.consumer_key = consumer_key
        self.consumer_secret = consumer_secret
        self.shortcode = shortcode
        self.passkey = passkey
        self.callback_url = callback_url
        self.access_token = None
    
    def get_access_token(self):
        """Get OAuth access token from Safaricom"""
        # In production: actual API call
        # For demo: return mock token
        return "mock_access_token"
    
    def stk_push(self, phone_number, amount, account_reference, transaction_desc):
        """Initiate STK Push payment"""
        # In production: actual STK Push API call
        # For demo: simulate success
        return {
            'success': True,
            'checkout_request_id': f"REQ_{datetime.now().strftime('%Y%m%d%H%M%S')}",
            'response_code': '0',
            'response_description': 'Success. Request accepted for processing'
        }
    
    def b2c_payment(self, phone_number, amount, transaction_id):
        """Process B2C payment for buyback refunds"""
        # In production: actual B2C API call
        # For demo: simulate success
        return {
            'success': True,
            'conversation_id': f"CONV_{transaction_id}",
            'transaction_id': f"TXN_{transaction_id}",
            'response_code': '0'
        }
    
    def query_status(self, checkout_request_id):
        """Query transaction status"""
        # In production: actual query API call
        return {
            'success': True,
            'result_code': '0',
            'result_desc': 'Success'
        }

# Singleton instance
mpesa = MpesaIntegration(None, None, None, None, None)

def init_mpesa(consumer_key, consumer_secret, shortcode, passkey, callback_url):
    global mpesa
    mpesa = MpesaIntegration(consumer_key, consumer_secret, shortcode, passkey, callback_url)

def stk_push(phone, amount, account_ref="StadiSoka"):
    return mpesa.stk_push(phone, amount, account_ref, "Ticket Purchase")

def b2c_payment(phone, amount, transaction_id):
    return mpesa.b2c_payment(phone, amount, transaction_id)