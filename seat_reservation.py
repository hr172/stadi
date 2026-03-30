from models import db, SeatHold, Ticket
from datetime import datetime, timedelta
from config import Config

def hold_seat(match_id, user_id, category, seat_number):
    """Create a 10-minute hold on a seat"""
    # Check if already held or sold
    if not is_seat_available(match_id, category, seat_number):
        return None
    
    expires_at = datetime.now() + timedelta(minutes=Config.SEAT_HOLD_MINUTES)
    hold = SeatHold(
        match_id=match_id,
        user_id=user_id,
        category=category,
        seat_number=seat_number,
        expires_at=expires_at
    )
    db.session.add(hold)
    db.session.commit()
    return hold

def is_seat_available(match_id, category, seat_number):
    """Check if a seat is available for purchase"""
    # Check sold tickets
    sold = Ticket.query.filter_by(
        match_id=match_id,
        seat_category=category,
        seat_number=seat_number,
        status='active'
    ).first()
    if sold:
        return False
    
    # Check active holds
    hold = SeatHold.query.filter_by(
        match_id=match_id,
        category=category,
        seat_number=seat_number
    ).filter(SeatHold.expires_at > datetime.now()).first()
    if hold:
        return False
    
    return True

def release_hold(hold_id):
    """Release a held seat"""
    hold = SeatHold.query.get(hold_id)
    if hold:
        db.session.delete(hold)
        db.session.commit()
        return True
    return False

def get_hold_expiry(hold_id):
    """Get expiration time of a hold"""
    hold = SeatHold.query.get(hold_id)
    if hold:
        return hold.expires_at
    return None

def cleanup_expired_holds():
    """Remove expired seat holds (run by background job)"""
    expired = SeatHold.query.filter(SeatHold.expires_at < datetime.now()).all()
    for hold in expired:
        db.session.delete(hold)
    db.session.commit()
    return len(expired)