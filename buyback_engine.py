from models import db, Ticket, BuybackRecord, SeatConfig, Match
from wallet import credit_wallet
from datetime import datetime

def is_buyback_eligible(match_id, user_id, ticket):
    """Check all three guard conditions for buyback"""
    from config import Config
    
    # Guard 1: Event sell-through >= 80%
    configs = SeatConfig.query.filter_by(match_id=match_id).all()
    total_capacity = sum(c.capacity for c in configs)
    sold_count = Ticket.query.filter_by(match_id=match_id, status='active').count()
    
    if total_capacity == 0 or (sold_count / total_capacity) < Config.BUYBACK_THRESHOLD:
        return False, f"Buyback not yet active. {int(Config.BUYBACK_THRESHOLD*100)}% sell-through required."
    
    # Guard 2: Platform inventory < 15% of total
    returned_count = Ticket.query.filter_by(match_id=match_id, status='returned').count()
    if returned_count / total_capacity >= Config.BUYBACK_CAP:
        return False, f"Buyback capacity reached ({int(Config.BUYBACK_CAP*100)}% cap)"
    
    # Guard 3: User buybacks for event < 2
    user_returns = BuybackRecord.query.filter_by(user_id=user_id).join(Ticket).filter(Ticket.match_id == match_id).count()
    if user_returns >= Config.MAX_BUYBACKS_PER_USER:
        return False, f"Personal limit reached (max {Config.MAX_BUYBACKS_PER_USER} per event)"
    
    # Special: VVIP requires manual approval
    if ticket.seat_category == 'VVIP':
        return False, "VVIP buybacks require manual approval. Contact stadium office."
    
    return True, "Eligible"

def process_buyback(ticket):
    """Process buyback and credit refund to wallet"""
    from config import Config
    
    # Determine refund rate
    if ticket.ticket_type == 'group':
        refund_rate = 0.80  # 20% penalty for groups
    else:
        refund_rate = 0.90  # 10% penalty for singles
    
    refund_kes = int(ticket.price_paid * refund_rate)
    retention = ticket.price_paid - refund_kes
    
    # Update ticket status
    ticket.status = 'returned'
    
    # Record buyback
    record = BuybackRecord(
        ticket_id=ticket.id,
        user_id=ticket.user_id,
        match_id=ticket.match_id,
        original_price_kes=ticket.price_paid,
        refund_amount_kes=refund_kes,
        platform_retention_kes=retention,
        refund_status='completed'
    )
    db.session.add(record)
    
    # Update user stats
    user = ticket.user
    user.total_buybacks += 1
    
    # Credit user's wallet
    credit_wallet(ticket.user_id, refund_kes, f"Buyback refund for {ticket.match.home_team} vs {ticket.match.away_team} - Seat {ticket.seat_number}")
    
    db.session.commit()
    
    # TODO: Re-list ticket at 110% price if primary stock exhausted
    # This would be handled by a background job
    
    return refund_kes

def calculate_buyback_savings(ticket):
    """Calculate potential refund amount for display"""
    if ticket.ticket_type == 'group':
        return int(ticket.price_paid * 0.80)
    return int(ticket.price_paid * 0.90)