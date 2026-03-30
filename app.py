import os
import uuid
import random
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, flash, jsonify, session
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import func

from config import Config
from models import db, User, Match, SeatConfig, Ticket, BuybackRecord, Wallet, WalletTransaction, TicketEntry, SeatHold, AuditLog
from wallet import init_wallet, get_wallet_balance, credit_wallet, debit_wallet, process_withdrawal, request_mpesa_topup
from totp_utils import generate_totp_secret, get_totp_uri, verify_totp, generate_qr_base64
from buyback_engine import is_buyback_eligible, process_buyback
from seat_reservation import hold_seat, release_hold, is_seat_available, get_hold_expiry
from group_seat_finder import find_adjacent_seats, find_adjacent_clusters_for_map

app = Flask(__name__)
app.config.from_object(Config)
db.init_app(app)
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role != 'admin':
            flash('Admin access required', 'danger')
            return redirect(url_for('dashboard'))
        return f(*args, **kwargs)
    return decorated_function

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# ==================== AUTHENTICATION ROUTES ====================

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password']
        phone = request.form['phone']
        
        if User.query.filter_by(username=username).first():
            flash('Username already exists', 'danger')
            return redirect(url_for('register'))
        if User.query.filter_by(email=email).first():
            flash('Email already registered', 'danger')
            return redirect(url_for('register'))
        
        hashed_pw = generate_password_hash(password)
        user = User(username=username, email=email, password_hash=hashed_pw, phone=phone, role='fan')
        db.session.add(user)
        db.session.commit()
        init_wallet(user.id)
        
        flash('Registration successful! Please login.', 'success')
        return redirect(url_for('login'))
    
    return render_template('auth/register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username).first()
        
        if user and check_password_hash(user.password_hash, password):
            login_user(user)
            if user.role == 'admin':
                return redirect(url_for('admin_dashboard'))
            return redirect(url_for('dashboard'))
        
        flash('Invalid username or password', 'danger')
    
    return render_template('auth/login.html')

@app.route('/admin/login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        user = User.query.filter_by(username=username, role='admin').first()
        
        if user and check_password_hash(user.password_hash, password):
            login_user(user)
            return redirect(url_for('admin_dashboard'))
        
        flash('Invalid admin credentials', 'danger')
    
    return render_template('auth/admin_login.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for('login'))

# ==================== USER DASHBOARD ====================

@app.route('/')
@app.route('/dashboard')
@login_required
def dashboard():
    upcoming_matches = Match.query.filter(Match.kickoff > datetime.now()).order_by(Match.kickoff).all()
    wallet_balance = get_wallet_balance(current_user.id)
    return render_template('user/dashboard.html', matches=upcoming_matches, wallet_balance=wallet_balance)

@app.route('/match/<int:match_id>')
@login_required
def match_detail(match_id):
    match = Match.query.get_or_404(match_id)
    return render_template('tickets/match_detail.html', match=match)

# ==================== PURCHASE FLOW ====================

@app.route('/purchase/select_type/<int:match_id>', methods=['POST'])
@login_required
def select_purchase_type(match_id):
    ticket_type = request.form.get('ticket_type')
    session['purchase_type'] = ticket_type
    session['match_id'] = match_id
    
    if ticket_type == 'group':
        return redirect(url_for('group_select_size', match_id=match_id))
    else:
        return redirect(url_for('select_category', match_id=match_id))

@app.route('/purchase/group/size/<int:match_id>', methods=['GET', 'POST'])
@login_required
def group_select_size(match_id):
    if request.method == 'POST':
        group_size = int(request.form['group_size'])
        session['group_size'] = group_size
        return redirect(url_for('select_category', match_id=match_id))
    
    return render_template('tickets/group/group_size_select.html', match_id=match_id)

@app.route('/purchase/select_category/<int:match_id>', methods=['GET', 'POST'])
@login_required
def select_category(match_id):
    ticket_type = session.get('purchase_type')
    group_size = session.get('group_size')
    match = Match.query.get_or_404(match_id)
    
    # Get available categories based on ticket type
    categories = SeatConfig.query.filter_by(match_id=match_id).all()
    if ticket_type == 'group':
        categories = [c for c in categories if c.seating_category in ['Regular', 'VIP']]
    
    if request.method == 'POST':
        category = request.form['category']
        session['selected_category'] = category
        return redirect(url_for('select_mode', match_id=match_id))
    
    return render_template('tickets/category_select.html', match=match, categories=categories, ticket_type=ticket_type, group_size=group_size)

@app.route('/purchase/select_mode/<int:match_id>')
@login_required
def select_mode(match_id):
    return render_template('tickets/mode_select.html', match_id=match_id)

@app.route('/purchase/random/single/<int:match_id>')
@login_required
def random_single(match_id):
    category = session.get('selected_category')
    if not category:
        flash('Please select a category first', 'danger')
        return redirect(url_for('select_category', match_id=match_id))
    
    config = SeatConfig.query.filter_by(match_id=match_id, seating_category=category).first()
    if not config:
        flash('Category not available', 'danger')
        return redirect(url_for('select_category', match_id=match_id))
    
    # Find available seats
    sold = [t.seat_number for t in Ticket.query.filter_by(match_id=match_id, seat_category=category, status='active').all()]
    held = [h.seat_number for h in SeatHold.query.filter_by(match_id=match_id, category=category).filter(SeatHold.expires_at > datetime.now()).all()]
    unavailable = set(sold + held)
    
    available_seats = [s for s in range(1, config.capacity + 1) if s not in unavailable]
    if not available_seats:
        flash('No seats available in this category', 'danger')
        return redirect(url_for('select_category', match_id=match_id))
    
    chosen_seat = random.choice(available_seats)
    
    # Hold the seat
    hold = hold_seat(match_id, current_user.id, category, chosen_seat)
    if not hold:
        flash('Seat no longer available', 'danger')
        return redirect(url_for('select_category', match_id=match_id))
    
    session['selected_seats'] = [chosen_seat]
    return redirect(url_for('checkout', match_id=match_id))

@app.route('/purchase/random/group/<int:match_id>')
@login_required
def random_group(match_id):
    category = session.get('selected_category')
    group_size = session.get('group_size', 3)
    
    if not category:
        flash('Please select a category first', 'danger')
        return redirect(url_for('select_category', match_id=match_id))
    
    config = SeatConfig.query.filter_by(match_id=match_id, seating_category=category).first()
    if not config:
        flash('Category not available', 'danger')
        return redirect(url_for('select_category', match_id=match_id))
    
    # Find available seats
    sold = [t.seat_number for t in Ticket.query.filter_by(match_id=match_id, seat_category=category, status='active').all()]
    held = [h.seat_number for h in SeatHold.query.filter_by(match_id=match_id, category=category).filter(SeatHold.expires_at > datetime.now()).all()]
    occupied = set(sold + held)
    
    all_seats = list(range(1, config.capacity + 1))
    available = [s for s in all_seats if s not in occupied]
    
    # Find adjacent seats
    adjacent = find_adjacent_seats(available, group_size)
    if not adjacent:
        flash(f'No {group_size} consecutive seats available in {category}', 'warning')
        return redirect(url_for('select_category', match_id=match_id))
    
    # Hold all seats
    for seat in adjacent:
        hold_seat(match_id, current_user.id, category, seat)
    
    session['selected_seats'] = adjacent
    
    # Calculate discount
    if group_size == 3:
        discount = 0.10
    else:
        discount = 0.14
    
    per_seat_price = int(config.price_kes * (1 - discount))
    total_price = group_size * per_seat_price
    
    return render_template('tickets/group/random_result.html', 
                         seats=adjacent, group_size=group_size, total_price=total_price,
                         discount_percent=int(discount*100), config=config, match_id=match_id)

@app.route('/purchase/interactive/single/<int:match_id>')
@login_required
def interactive_single(match_id):
    category = session.get('selected_category')
    config = SeatConfig.query.filter_by(match_id=match_id, seating_category=category).first()
    return render_template('tickets/single/interactive_map.html', match_id=match_id, config=config)

@app.route('/purchase/interactive/group/<int:match_id>')
@login_required
def interactive_group(match_id):
    category = session.get('selected_category')
    group_size = session.get('group_size', 3)
    config = SeatConfig.query.filter_by(match_id=match_id, seating_category=category).first()
    
    # Find available seats and clusters
    sold = [t.seat_number for t in Ticket.query.filter_by(match_id=match_id, seat_category=category, status='active').all()]
    held = [h.seat_number for h in SeatHold.query.filter_by(match_id=match_id, category=category).filter(SeatHold.expires_at > datetime.now()).all()]
    occupied = set(sold + held)
    
    all_seats = list(range(1, config.capacity + 1))
    available = [s for s in all_seats if s not in occupied]
    clusters = find_adjacent_clusters_for_map(available, group_size)
    
    return render_template('tickets/group/interactive_map.html', match_id=match_id, config=config, clusters=clusters, group_size=group_size)

# ==================== API ENDPOINTS ====================

@app.route('/api/seats/<int:match_id>/<string:category>')
@login_required
def get_seat_grid(match_id, category):
    config = SeatConfig.query.filter_by(match_id=match_id, seating_category=category).first()
    if not config:
        return jsonify({'error': 'Category not found'}), 404
    
    sold = [t.seat_number for t in Ticket.query.filter_by(match_id=match_id, seat_category=category, status='active').all()]
    held = [h.seat_number for h in SeatHold.query.filter_by(match_id=match_id, category=category).filter(SeatHold.expires_at > datetime.now()).all()]
    held_by_user = [h.seat_number for h in SeatHold.query.filter_by(match_id=match_id, category=category, user_id=current_user.id).filter(SeatHold.expires_at > datetime.now()).all()]
    
    seats = []
    for seat_num in range(1, config.capacity + 1):
        if seat_num in sold:
            status = 'sold'
        elif seat_num in held:
            if seat_num in held_by_user:
                status = 'held_by_user'
            else:
                status = 'held'
        else:
            status = 'available'
        seats.append({'number': seat_num, 'status': status})
    
    return jsonify({'seats': seats, 'capacity': config.capacity})

@app.route('/api/hold_seat', methods=['POST'])
@login_required
def hold_seat_api():
    data = request.json
    match_id = data['match_id']
    category = data['category']
    seat_number = data['seat_number']
    
    if not is_seat_available(match_id, category, seat_number):
        return jsonify({'success': False, 'message': 'Seat no longer available'})
    
    hold = hold_seat(match_id, current_user.id, category, seat_number)
    if hold:
        return jsonify({'success': True, 'hold_id': hold.id, 'expires_at': hold.expires_at.isoformat()})
    
    return jsonify({'success': False, 'message': 'Could not hold seat'})

@app.route('/api/hold_cluster', methods=['POST'])
@login_required
def hold_cluster_api():
    data = request.json
    match_id = data['match_id']
    category = data['category']
    seats = data['seats']
    
    holds = []
    for seat in seats:
        if not is_seat_available(match_id, category, seat):
            for h in holds:
                release_hold(h.id)
            return jsonify({'success': False, 'message': f'Seat {seat} no longer available'})
        hold = hold_seat(match_id, current_user.id, category, seat)
        holds.append(hold)
    
    session['selected_seats'] = seats
    return jsonify({'success': True, 'redirect': url_for('checkout', match_id=match_id)})

@app.route('/api/confirm_hold', methods=['POST'])
@login_required
def confirm_hold_api():
    data = request.json
    hold_id = data['hold_id']
    match_id = data['match_id']
    
    hold = SeatHold.query.get(hold_id)
    if not hold or hold.user_id != current_user.id or hold.expires_at < datetime.now():
        return jsonify({'success': False, 'message': 'Hold expired or invalid'})
    
    session['selected_seats'] = [hold.seat_number]
    return jsonify({'success': True, 'redirect': url_for('checkout', match_id=match_id)})

# ==================== CHECKOUT & PAYMENT ====================

@app.route('/checkout/<int:match_id>')
@login_required
def checkout(match_id):
    selected_seats = session.get('selected_seats', [])
    if not selected_seats:
        flash('No seats selected', 'danger')
        return redirect(url_for('match_detail', match_id=match_id))
    
    category = session.get('selected_category')
    config = SeatConfig.query.filter_by(match_id=match_id, seating_category=category).first()
    total_price = len(selected_seats) * config.price_kes
    
    return render_template('tickets/checkout.html', match_id=match_id, seats=selected_seats, 
                         total=total_price, config=config, seat_count=len(selected_seats))

@app.route('/payment/<int:match_id>', methods=['POST'])
@login_required
def process_payment(match_id):
    selected_seats = session.get('selected_seats', [])
    category = session.get('selected_category')
    ticket_type = session.get('purchase_type', 'single')
    group_size = session.get('group_size') if ticket_type == 'group' else None
    
    config = SeatConfig.query.filter_by(match_id=match_id, seating_category=category).first()
    
    # Calculate price with discount for groups
    if ticket_type == 'group' and group_size:
        discount = 0.10 if group_size == 3 else 0.14
        per_seat_price = int(config.price_kes * (1 - discount))
    else:
        per_seat_price = config.price_kes
    
    total = len(selected_seats) * per_seat_price
    
    # Check wallet balance
    if get_wallet_balance(current_user.id) < total:
        flash('Insufficient wallet balance. Please top up.', 'danger')
        return redirect(url_for('wallet_page'))
    
    # Deduct from wallet
    if not debit_wallet(current_user.id, total, f"Purchase {len(selected_seats)} tickets for match {match_id}"):
        flash('Payment failed', 'danger')
        return redirect(url_for('checkout', match_id=match_id))
    
    # Create tickets
    tickets = []
    for seat in selected_seats:
        totp_secret = generate_totp_secret()
        ticket = Ticket(
            match_id=match_id,
            user_id=current_user.id,
            seat_category=category,
            seat_number=seat,
            price_paid=per_seat_price,
            totp_secret=totp_secret,
            ticket_type=ticket_type,
            group_size=group_size,
            status='active'
        )
        db.session.add(ticket)
        tickets.append(ticket)
    
    # Update user stats
    current_user.total_purchases += len(selected_seats)
    db.session.commit()
    
    # Clear session
    session.pop('selected_seats', None)
    session.pop('purchase_type', None)
    session.pop('selected_category', None)
    session.pop('group_size', None)
    
    flash(f'Successfully purchased {len(tickets)} ticket(s)!', 'success')
    return render_template('tickets/purchase_success.html', tickets=tickets)

# ==================== WALLET ====================

@app.route('/wallet')
@login_required
def wallet_page():
    balance = get_wallet_balance(current_user.id)
    transactions = WalletTransaction.query.join(Wallet).filter(Wallet.user_id == current_user.id).order_by(WalletTransaction.created_at.desc()).limit(20).all()
    return render_template('user/wallet.html', balance=balance, transactions=transactions)

@app.route('/wallet/topup', methods=['POST'])
@login_required
def topup_wallet():
    amount = int(request.form['amount'])
    success, message = request_mpesa_topup(current_user.id, amount, current_user.phone)
    
    if success:
        flash(f'M-Pesa STK Push sent to {current_user.phone}. Please enter PIN to complete.', 'info')
    else:
        flash(message, 'danger')
    
    return redirect(url_for('wallet_page'))

@app.route('/wallet/withdraw', methods=['POST'])
@login_required
def withdraw_wallet():
    amount = int(request.form['amount'])
    success, msg = process_withdrawal(current_user.id, amount)
    flash(msg, 'success' if success else 'danger')
    return redirect(url_for('wallet_page'))

# ==================== MY TICKETS & TOTP ====================

@app.route('/my_tickets')
@login_required
def my_tickets():
    tickets = Ticket.query.filter_by(user_id=current_user.id, status='active').order_by(Ticket.purchased_at.desc()).all()
    return render_template('user/my_tickets.html', tickets=tickets)

@app.route('/ticket/<int:ticket_id>/totp')
@login_required
def ticket_totp(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    if ticket.user_id != current_user.id:
        flash('Unauthorized', 'danger')
        return redirect(url_for('my_tickets'))
    
    totp_uri = get_totp_uri(ticket.totp_secret, account_name=current_user.username)
    qr_base64 = generate_qr_base64(totp_uri)
    return render_template('tickets/totp_display.html', ticket=ticket, qr_base64=qr_base64)

# ==================== BUYBACK ====================

@app.route('/buyback/<int:ticket_id>', methods=['POST'])
@login_required
def request_buyback(ticket_id):
    ticket = Ticket.query.get_or_404(ticket_id)
    
    if ticket.user_id != current_user.id:
        flash('Unauthorized', 'danger')
        return redirect(url_for('my_tickets'))
    
    if ticket.status != 'active':
        flash('Ticket already returned or used', 'warning')
        return redirect(url_for('my_tickets'))
    
    eligible, msg = is_buyback_eligible(ticket.match_id, current_user.id, ticket)
    if not eligible:
        flash(msg, 'warning')
        return redirect(url_for('my_tickets'))
    
    refund_amount = process_buyback(ticket)
    if refund_amount:
        flash(f'Buyback successful! KES {refund_amount} credited to your wallet.', 'success')
    else:
        flash('Buyback failed. Please try again.', 'danger')
    
    return redirect(url_for('my_tickets'))

# ==================== GATE VALIDATION ====================

@app.route('/gate')
@login_required
def gate_terminal():
    gate_id = request.args.get('gate_id', 1)
    return render_template('gate/gate_terminal.html', gate_id=gate_id)

@app.route('/gate/validate', methods=['POST'])
def gate_validate():
    data = request.json
    code = data.get('code')
    gate_id = data.get('gate_id', 1)
    
    # Find ticket by TOTP code
    active_tickets = Ticket.query.filter_by(status='active').all()
    ticket = None
    
    for t in active_tickets:
        if verify_totp(t.totp_secret, code):
            ticket = t
            break
    
    if not ticket:
        return jsonify({'success': False, 'message': 'Invalid TOTP code'})
    
    # Check re-entry eligibility
    can_enter, reason, count = TicketEntry.can_reenter(ticket.id)
    
    if not can_enter:
        messages = {
            'max_reentries_exceeded': 'Maximum re-entries reached for today',
            'no_initial_entry': 'No initial entry recorded'
        }
        return jsonify({'success': False, 'message': messages.get(reason, 'Entry denied')})
    
    # Record entry
    if reason == 'first_entry':
        entry_type = 'entry'
        message = 'First entry granted. Enjoy the match!'
    else:
        entry_type = 'reentry'
        message = f'Re-entry #{count} granted'
    
    entry = TicketEntry(ticket_id=ticket.id, entry_type=entry_type, gate_id=gate_id)
    db.session.add(entry)
    
    # Update attendance stats
    user = User.query.get(ticket.user_id)
    if entry_type == 'entry':
        user.total_attended += 1
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'message': message,
        'entry_type': entry_type,
        'seat': f"{ticket.seat_category} - Seat {ticket.seat_number}",
        'match': f"{ticket.match.home_team} vs {ticket.match.away_team}"
    })

# ==================== ADMIN ROUTES ====================

@app.route('/admin')
@admin_required
def admin_dashboard():
    matches = Match.query.order_by(Match.kickoff.desc()).all()
    total_users = User.query.count()
    total_tickets = Ticket.query.filter_by(status='active').count()
    total_revenue = db.session.query(func.sum(WalletTransaction.amount_kes)).filter(
        WalletTransaction.transaction_type == 'debit'
    ).scalar() or 0
    
    return render_template('admin/admin_dashboard.html', 
                         matches=matches, total_users=total_users, 
                         total_tickets=total_tickets, total_revenue=total_revenue)

@app.route('/admin/analytics')
@admin_required
def admin_analytics():
    from datetime import timedelta
    
    # Revenue trend (last 7 days)
    revenue_labels = []
    revenue_data = []
    for i in range(6, -1, -1):
        date = datetime.now() - timedelta(days=i)
        revenue_labels.append(date.strftime('%a, %b %d'))
        
        day_start = datetime(date.year, date.month, date.day)
        day_end = day_start + timedelta(days=1)
        
        day_revenue = db.session.query(func.sum(WalletTransaction.amount_kes)).filter(
            WalletTransaction.transaction_type == 'debit',
            WalletTransaction.created_at >= day_start,
            WalletTransaction.created_at < day_end
        ).scalar() or 0
        revenue_data.append(day_revenue)
    
    # Category sales
    category_stats = db.session.query(
        Ticket.seat_category, func.count(Ticket.id)
    ).filter_by(status='active').group_by(Ticket.seat_category).all()
    category_labels = [s[0] for s in category_stats]
    category_data = [s[1] for s in category_stats]
    
    # Buyback activity
    buyback_labels = []
    buyback_returns = []
    buyback_resold = []
    for i in range(6, -1, -1):
        date = datetime.now() - timedelta(days=i)
        buyback_labels.append(date.strftime('%a'))
        
        day_start = datetime(date.year, date.month, date.day)
        day_end = day_start + timedelta(days=1)
        
        returns = BuybackRecord.query.filter(
            BuybackRecord.created_at >= day_start,
            BuybackRecord.created_at < day_end
        ).count()
        buyback_returns.append(returns)
        
        resold = Ticket.query.filter(
            Ticket.purchased_at >= day_start,
            Ticket.purchased_at < day_end
        ).count()
        buyback_resold.append(resold)
    
    # Total revenue
    total_revenue = db.session.query(func.sum(WalletTransaction.amount_kes)).filter(
        WalletTransaction.transaction_type == 'debit'
    ).scalar() or 0
    
    tickets_sold = Ticket.query.filter_by(status='active').count()
    buyback_count = BuybackRecord.query.count()
    buyback_rate = (buyback_count / tickets_sold * 100) if tickets_sold > 0 else 0
    
    return render_template('admin/analytics.html',
                         revenue_labels=revenue_labels, revenue_data=revenue_data,
                         category_labels=category_labels, category_data=category_data,
                         buyback_labels=buyback_labels, buyback_returns=buyback_returns,
                         buyback_resold=buyback_resold, total_revenue=total_revenue,
                         tickets_sold=tickets_sold, buyback_rate=buyback_rate)

@app.route('/admin/add_match', methods=['GET', 'POST'])
@admin_required
def add_match():
    if request.method == 'POST':
        home_team = request.form['home_team']
        away_team = request.form['away_team']
        kickoff = datetime.strptime(request.form['kickoff'], '%Y-%m-%dT%H:%M')
        venue = request.form.get('venue', 'Kasarani Stadium')
        
        match = Match(home_team=home_team, away_team=away_team, kickoff=kickoff, venue=venue)
        db.session.add(match)
        db.session.commit()
        
        # Add seat configurations
        regular_price = int(request.form.get('regular_price', 250))
        vip_price = int(request.form.get('vip_price', 800))
        vvip_price = int(request.form.get('vvip_price', 1500))
        
        configs = [
            SeatConfig(match_id=match.id, seating_category='Regular', capacity=5000, price_kes=regular_price),
            SeatConfig(match_id=match.id, seating_category='VIP', capacity=500, price_kes=vip_price),
            SeatConfig(match_id=match.id, seating_category='VVIP', capacity=50, price_kes=vvip_price)
        ]
        for config in configs:
            db.session.add(config)
        db.session.commit()
        
        flash(f'Match {home_team} vs {away_team} added successfully!', 'success')
        return redirect(url_for('admin_dashboard'))
    
    return render_template('admin/add_match.html')

@app.route('/admin/match/<int:match_id>/delete', methods=['POST'])
@admin_required
def delete_match(match_id):
    match = Match.query.get_or_404(match_id)
    match_name = f"{match.home_team} vs {match.away_team}"
    db.session.delete(match)
    db.session.commit()
    flash(f'Match {match_name} deleted', 'success')
    return redirect(url_for('admin_dashboard'))

# ==================== ERROR HANDLERS ====================

@app.errorhandler(404)
def not_found(error):
    return render_template('errors/404.html'), 404

@app.errorhandler(500)
def internal_error(error):
    db.session.rollback()
    return render_template('errors/500.html'), 500

# ==================== RUN APP ====================

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        
        # Create admin user if not exists
        if not User.query.filter_by(role='admin').first():
            admin = User(
                username='admin',
                email='admin@stadi.com',
                password_hash=generate_password_hash('admin123'),
                phone='+254700000000',
                role='admin'
            )
            db.session.add(admin)
            db.session.commit()
            init_wallet(admin.id)
            print(" Admin user created: admin/admin123")
        
        print(" Stadi Soka-Ticket System Ready!")
        print(" Access at: http://127.0.0.1:5000")
    
    app.run(debug=True, host='0.0.0.0', port=5000)