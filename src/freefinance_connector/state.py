"""Durable at-most-once submission journal; uncertain writes are never blindly replayed."""
import json
import os
from pathlib import Path
import sqlite3
import threading

class State:
    def __init__(self, path):
        os.umask(0o077)
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.db = sqlite3.connect(path, timeout=30, check_same_thread=False)
        self.lock = threading.RLock()
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''CREATE TABLE IF NOT EXISTS plans(id TEXT PRIMARY KEY, body TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS operations(key TEXT PRIMARY KEY, digest TEXT NOT NULL,
              status TEXT NOT NULL, result TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);''')
        self.db.commit()
        path.chmod(0o600)

    def save_plan(self, key, body):
        with self.lock, self.db:
            self.db.execute('INSERT OR IGNORE INTO plans VALUES (?,?)', (key, json.dumps(body, sort_keys=True)))

    def plan(self, key):
        with self.lock:
            row = self.db.execute('SELECT body FROM plans WHERE id=?', (key,)).fetchone()
        if not row:
            raise ValueError('Unknown plan ID.')
        return json.loads(row[0])

    def operation(self, key, digest, send, verify, *, preflight=None):
        with self.lock:
            self.db.execute('BEGIN IMMEDIATE')
            row = self.db.execute('SELECT digest,status,result FROM operations WHERE key=?', (key,)).fetchone()
            if row:
                self.db.rollback()
                if row[0] != digest:
                    raise ValueError('An operation with this identity exists with different data. Review the existing record.')
                if row[1] == 'done':
                    return json.loads(row[2])
                if row[2]:
                    result = json.loads(row[2])
                    verify(result)  # GET-only recovery; never replay a submitted write.
                    with self.db:
                        self.db.execute('UPDATE operations SET status=? WHERE key=?', ('done',key))
                    return result
                raise ValueError('Submission is pending or uncertain. Inspect remote records and local history; automatic retry is blocked.')
            self.db.execute('INSERT INTO operations(key,digest,status) VALUES (?,?,?)', (key,digest,'pending'))
            self.db.commit()
        # No transaction lock over network I/O; a concurrent process sees pending and cannot duplicate.
        if preflight is not None:
            try:
                preflight()  # Read-only checks. No request to create the record has been sent yet.
            except Exception:
                with self.lock, self.db:
                    self.db.execute("DELETE FROM operations WHERE key=? AND status='pending'", (key,))
                raise
        try:
            result = send()
            # Save the remote response BEFORE read-back so a read failure retains the remote ID.
            with self.lock, self.db:
                self.db.execute('UPDATE operations SET status=?,result=? WHERE key=?',
                                ('submitted',json.dumps(result),key))
            verify(result)
        except Exception:
            with self.lock, self.db:
                self.db.execute("UPDATE operations SET status=? WHERE key=? AND status != 'done'", ('uncertain',key))
            raise
        with self.lock, self.db:
            self.db.execute('UPDATE operations SET status=? WHERE key=?', ('done',key))
        return result

    def history(self):
        with self.lock:
            return [dict(zip(('key','status','created_at','remote_result'),r)) for r in self.db.execute(
                'SELECT key,status,created_at,result FROM operations ORDER BY created_at DESC LIMIT 50')]
