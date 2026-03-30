import pyotp
import qrcode
from io import BytesIO
import base64

def generate_totp_secret():
    """Generate a random base32 secret for TOTP"""
    return pyotp.random_base32()

def get_totp_uri(secret, account_name="Fan", issuer_name="StadiSoka"):
    """Generate provisioning URI for QR code"""
    return pyotp.totp.TOTP(secret).provisioning_uri(
        name=account_name,
        issuer_name=issuer_name
    )

def verify_totp(secret, code, valid_window=1):
    """Verify TOTP code with ±30 second window"""
    totp = pyotp.TOTP(secret)
    return totp.verify(code, valid_window=valid_window)

def generate_qr_base64(uri):
    """Generate QR code as base64 string for HTML embedding"""
    qr = qrcode.make(uri)
    buffered = BytesIO()
    qr.save(buffered, format="PNG")
    img_str = base64.b64encode(buffered.getvalue()).decode()
    return f"data:image/png;base64,{img_str}"

def get_current_totp_code(secret):
    """Get current 6-digit TOTP code"""
    totp = pyotp.TOTP(secret)
    return totp.now()