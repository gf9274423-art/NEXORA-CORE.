import hashlib
import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timezone, timedelta
from pathlib import Path
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

router = APIRouter(tags=['accounts'])
DB_PATH = Path(os.getenv('NEXORA_DB_PATH', str(Path(__file__).resolve().parent / 'nexora.db')))

class AuthRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254, pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')
    password: str = Field(min_length=8, max_length=128)

def connect():
    db = sqlite3.connect(DB_PATH, timeout=20)
    db.row_factory = sqlite3.Row
    return db

def init_accounts():
    with connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT NOT NULL UNIQUE COLLATE NOCASE, password_hash TEXT NOT NULL, created_at TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS history (id INTEGER PRIMARY KEY AUTOINCREMENT, question TEXT NOT NULL, answer TEXT NOT NULL, created_at TEXT NOT NULL, user_id INTEGER REFERENCES users(id))')
        db.execute('CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires_at TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS projects (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, name TEXT NOT NULL, project_type TEXT NOT NULL, download_url TEXT NOT NULL, created_at TEXT NOT NULL)')
        cols = {r['name'] for r in db.execute('PRAGMA table_info(history)').fetchall()}
        if cols and 'user_id' not in cols:
            db.execute('ALTER TABLE history ADD COLUMN user_id INTEGER REFERENCES users(id)')

init_accounts()

def password_hash(password, salt=None):
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), salt, 310000)
    return salt.hex() + '$' + digest.hex()

def password_ok(password, saved):
    try:
        salt, digest = saved.split('$', 1)
        candidate = password_hash(password, bytes.fromhex(salt)).split('$', 1)[1]
        return hmac.compare_digest(candidate, digest)
    except (ValueError, TypeError):
        return False

def current_user(request: Request):
    token = request.cookies.get('nexora_session', '')
    if not token:
        raise HTTPException(status_code=401, detail='Entre na sua conta para continuar.')
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    with connect() as db:
        row = db.execute('SELECT users.id, users.email FROM sessions JOIN users ON users.id=sessions.user_id WHERE sessions.token_hash=? AND sessions.expires_at>?', (token_hash, datetime.now(timezone.utc).isoformat())).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail='Sua sessão expirou. Entre novamente.')
    return {'id': row['id'], 'email': row['email']}

def set_session(user_id, request, response):
    token = secrets.token_urlsafe(48)
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    expires = datetime.now(timezone.utc) + timedelta(days=365)
    with connect() as db:
        db.execute('INSERT INTO sessions(token_hash,user_id,expires_at) VALUES(?,?,?)', (token_hash,user_id,expires.isoformat()))
    response.set_cookie('nexora_session', token, httponly=True, secure=request.url.scheme == 'https', samesite='lax', max_age=31536000, path='/')

@router.post('/auth/register')
def register(data: AuthRequest, request: Request, response: Response):
    email = data.email.strip().lower()
    try:
        with connect() as db:
            cur = db.execute('INSERT INTO users(email,password_hash,created_at) VALUES(?,?,?)', (email,password_hash(data.password),datetime.now(timezone.utc).isoformat()))
        user_id = cur.lastrowid
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail='Este e-mail já possui uma conta.') from exc
    set_session(user_id, request, response)
    return {'ok': True, 'user': {'id': user_id, 'email': email}}

@router.post('/auth/login')
def login(data: AuthRequest, request: Request, response: Response):
    with connect() as db:
        row = db.execute('SELECT id,email,password_hash FROM users WHERE email=?', (data.email.strip().lower(),)).fetchone()
    if row is None or not password_ok(data.password, row['password_hash']):
        raise HTTPException(status_code=401, detail='E-mail ou senha incorretos.')
    set_session(row['id'], request, response)
    return {'ok': True, 'user': {'id': row['id'], 'email': row['email']}}

@router.get('/auth/me')
def me(request: Request):
    return {'user': current_user(request)}

@router.post('/auth/logout')
def logout(request: Request, response: Response):
    token = request.cookies.get('nexora_session', '')
    if token:
        with connect() as db:
            db.execute('DELETE FROM sessions WHERE token_hash=?', (hashlib.sha256(token.encode()).hexdigest(),))
    response.delete_cookie('nexora_session', path='/', httponly=True, samesite='lax')
    return {'ok': True}

@router.get('/my-projects')
def my_projects(request: Request):
    user = current_user(request)
    with connect() as db:
        rows = db.execute('SELECT id,name,project_type,download_url,created_at FROM projects WHERE user_id=? ORDER BY id DESC', (user['id'],)).fetchall()
    return {'projects': [dict(row) for row in rows]}
