import math
import uuid
from models import db, Wallet, WalletTransaction, User

def init_wallet(user_id):
    wallet = Wallet.query.filter_by(user_id=user_id).first()
    if not wallet:
        wallet = Wallet(user_id=user_id, balance_kes=0)
        db.session.add(wallet)
        db.session.commit()
    return wallet

def get_wallet_balance(user_id):
    wallet = Wallet.query.filter_by(user_id=user_id).first()
    return wallet.balance_kes if wallet else 0

def credit_wallet(user_id, amount_kes, description):
    wallet = Wallet.query.filter_by(user_id=user_id).first()
    if not wallet:
        wallet = init_wallet(user_id)
    
    wallet.balance_kes += amount_kes
    wallet.updated_at = db.func.now()
    
    tx = WalletTransaction(
        wallet_id=wallet.id,
        amount_kes=amount_kes,
        transaction_type='credit',
        description=description
    )
    db.session.add(tx)
    db.session.commit()
    return True

def debit_wallet(user_id, amount_kes, description):
    wallet = Wallet.query.filter_by(user_id=user_id).first()
    if not wallet or wallet.balance_kes < amount_kes:
        return False
    
    wallet.balance_kes -= amount_kes
    wallet.updated_at = db.func.now()
    
    tx = WalletTransaction(
        wallet_id=wallet.id,
        amount_kes=amount_kes,
        transaction_type='debit',
        description=description
    )
    db.session.add(tx)
    db.session.commit()
    return True

def process_withdrawal(user_id, amount_kes):
    from config import Config
    
    fee = math.floor(amount_kes * (Config.WITHDRAWAL_FEE_PERCENT / 100))
    total_deduct = amount_kes + fee
    
    if get_wallet_balance(user_id) < total_deduct:
        return False, f"Insufficient balance. Need KES {total_deduct} (includes {fee} fee)"
    
    if debit_wallet(user_id, total_deduct, f"Withdrawal KES {amount_kes} (fee {fee})"):
        return True, f"KES {amount_kes} withdrawn. Fee: KES {fee}. Check M-Pesa."
    
    return False, "Withdrawal failed"

def request_mpesa_topup(user_id, amount_kes, phone_number):
    """Initiate M-Pesa STK Push"""
    wallet = Wallet.query.filter_by(user_id=user_id).first()
    if not wallet:
        wallet = init_wallet(user_id)
    
    # Create pending transaction
    ref_id = str(uuid.uuid4())
    tx = WalletTransaction(
        wallet_id=wallet.id,
        amount_kes=amount_kes,
        transaction_type='pending',
        description=f"M-Pesa top-up request",
        reference_id=ref_id
    )
    db.session.add(tx)
    db.session.commit()
    
    # In production: Call M-Pesa API here
    # For demo: Simulate success
    import threading
    import time
    
    def simulate_callback():
        time.sleep(2)
        with db.session.begin():
            pending = WalletTransaction.query.get(tx.id)
            if pending and pending.transaction_type == 'pending':
                pending.transaction_type = 'credit'
                pending.description = f"M-Pesa top-up KES {amount_kes} - SUCCESS"
                wallet.balance_kes += amount_kes
                db.session.commit()
    
    threading.Thread(target=simulate_callback).start()
    
    return True, "STK Push sent"

def process_mpesa_callback(reference_id, success, amount=None):
    """Process M-Pesa callback"""
    tx = WalletTransaction.query.filter_by(reference_id=reference_id).first()
    if not tx:
        return False
    
    if success and amount:
        tx.transaction_type = 'credit'
        tx.description = f"M-Pesa payment confirmed - KES {amount}"
        
        wallet = Wallet.query.get(tx.wallet_id)
        wallet.balance_kes += amount
        db.session.commit()
        return True
    else:
        tx.transaction_type = 'failed'
        tx.description = "M-Pesa payment failed"
        db.session.commit()
        return False