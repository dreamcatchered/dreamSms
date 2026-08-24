#!/bin/bash
# Быстрая регистрация клиента sms_admin в DreamID
# Запустите на сервере: bash quick_register_client.sh

cd /home/dream/projects/auth

python3 << 'EOF'
import sqlite3
import json

db_path = 'dreamid.db'
client_id = 'sms_admin'
client_secret = '[REDACTED]'
client_name = 'dreamSMS Admin Panel'
redirect_uri = 'https://sms.dreampartners.online/admin/auth/callback'

try:
    conn = sqlite3.connect(db_path)
    c = conn.cursor()
    
    # Проверяем существует ли клиент
    c.execute("SELECT * FROM clients WHERE client_id = ?", (client_id,))
    existing = c.fetchone()
    
    if existing:
        print(f"✅ Клиент '{client_id}' уже существует!")
        print(f"   Обновляю данные...")
        
        # Обновляем
        uris_json = json.dumps([redirect_uri])
        c.execute("""
            UPDATE clients 
            SET client_secret = ?, 
                name = ?, 
                allowed_redirect_uris = ?
            WHERE client_id = ?
        """, (client_secret, client_name, uris_json, client_id))
        conn.commit()
        print("✅ Клиент обновлен!")
    else:
        print(f"📝 Создаю нового клиента '{client_id}'...")
        
        # Создаем
        uris_json = json.dumps([redirect_uri])
        c.execute("""
            INSERT INTO clients (client_id, client_secret, name, allowed_redirect_uris)
            VALUES (?, ?, ?, ?)
        """, (client_id, client_secret, client_name, uris_json))
        conn.commit()
        print("✅ Клиент создан!")
    
    conn.close()
    
    print("\n📋 Данные клиента:")
    print(f"   Client ID: {client_id}")
    print(f"   Client Secret: {client_secret}")
    print(f"   Redirect URI: {redirect_uri}")
    print("\n🎉 Готово! Теперь можно входить через https://sms.dreampartners.online/admin")
    
except Exception as e:
    print(f"❌ Ошибка: {e}")
    import traceback
    traceback.print_exc()
EOF
