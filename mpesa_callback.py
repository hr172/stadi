from flask import Blueprint, request, jsonify
from models import db, WalletTransaction, BuybackRecord, Ticket, User, AuditLog
from wallet import credit_wallet
from datetime import datetime

mpesa_bp = Blueprint('mpesa', __name__)

@mpesa_bp.route('/mpesa/callback/stkpush', methods=['POST'])
def stk_push_callback():
    """Handle STK Push payment confirmation"""
    data = request.json
    
    result_code = data.get('Body', {}).get('stkCallback', {}).get('ResultCode')
    checkout_request_id = data.get('Body', {}).get('stkCallback', {}).get('CheckoutRequestID')
    callback_metadata = data.get('Body', {}).get('stkCallback', {}).get('CallbackMetadata', {})
    
    # Extract amount and phone
    amount = None
    for item in callback_metadata.get('Item', []):
        if item.get('Name') == 'Amount':
            amount = item.get('Value')
    
    if result_code == '0':  # Success
        # Find pending transaction
        pending_tx = WalletTransaction.query.filter_by(reference_id=checkout_request_id, transaction_type='pending').first()
        if pending_tx:
            pending_tx.transaction_type = 'credit'
            pending_tx.description = f"M-Pesa payment confirmed - KES {amount}"
            
            # Credit wallet
            wallet = pending_tx.wallet
            wallet.balance_kes += amount
            db.session.commit()
            
            return jsonify({'ResultCode': 0, 'ResultDesc': 'Success'})
    
    else:  # Failure
        pending_tx = WalletTransaction.query.filter_by(reference_id=checkout_request_id, transaction_type='pending').first()
        if pending_tx:
            pending_tx.transaction_type = 'failed'
            pending_tx.description = f"M-Pesa payment failed - Code: {result_code}"
            db.session.commit()
    
    return jsonify({'ResultCode': 0, 'ResultDesc': 'Callback received'})

@mpesa_bp.route('/mpesa/callback/b2c', methods=['POST'])
def b2c_callback():
    """Handle B2C payment callback with rollback on failure"""
    data = request.json
    
    result = data.get('Result', {})
    result_code = result.get('ResultCode')
    conversation_id = result.get('ConversationID')
    transaction_id = result.get('TransactionID')
    
    # Find buyback record
    buyback = BuybackRecord.query.filter_by(reference_id=conversation_id).first()
    
    if result_code == '0':  # Success
        buyback.refund_status = 'completed'
        buyback.mpesa_transaction_id = transaction_id
        db.session.commit()
        
        # Log success
        audit = AuditLog(
            event_type='b2c_success',
            user_id=buyback.user_id,
            ticket_id=buyback.ticket_id,
            details=f"B2C payment successful: {transaction_id}"
        )
        db.session.add(audit)
        db.session.commit()
        
    else:  # Failed - ROLLBACK
        error_msg = result.get('ResultDesc', 'Unknown error')
        
        # Restore ticket status
        ticket = Ticket.query.get(buyback.ticket_id)
        if ticket:
            ticket.status = 'active'
            ticket.status = 'active'  # Restore ticket
        
        # Mark buyback as failed
        buyback.refund_status = 'failed'
        buyback.error_message = error_msg
        db.session.commit()
        
        # Log rollback
        audit = AuditLog(
            event_type='buyback_rollback',
            user_id=buyback.user_id,
            ticket_id=buyback.ticket_id,
            details=f"B2C failed: {error_msg}. Ticket restored."
        )
        db.session.add(audit)
        db.session.commit()
    
    return jsonify({'ResultCode': 0, 'ResultDesc': 'Processed'})

@mpesa_bp.route('/mpesa/callback/timeout', methods=['POST'])
def timeout_callback():
    """Handle STK Push timeout"""
    data = request.json
    checkout_request_id = data.get('CheckoutRequestID')
    
    pending_tx = WalletTransaction.query.filter_by(reference_id=checkout_request_id, transaction_type='pending').first()
    if pending_tx:
        pending_tx.transaction_type = 'failed'
        pending_tx.description = "M-Pesa payment timeout - user did not enter PIN"
        db.session.commit()
    
    return jsonify({'ResultCode': 0, 'ResultDesc': 'Timeout processed'})