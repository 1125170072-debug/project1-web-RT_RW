from werkzeug.security import generate_password_hash

password = "8103"  
hashed = generate_password_hash(password)

print(hashed)