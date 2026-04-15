"""
IT Admin Panel Backend - FastAPI Application
Login and User Management for IT Administration
"""

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
import secrets
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ============================================================================
# DATA STORAGE (In-memory)
# ============================================================================

users = [
    {"email": "admin@example.com", "temp_password": "admin123"},
]

logged_in_users = set()

# ============================================================================
# TEMPLATES
# ============================================================================

LOGIN_PAGE_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Login - IT Admin Panel</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
        }
        
        .login-container {
            background: white;
            border-radius: 10px;
            box-shadow: 0 10px 25px rgba(0, 0, 0, 0.2);
            width: 100%;
            max-width: 400px;
            padding: 40px;
        }
        
        .logo {
            text-align: center;
            margin-bottom: 30px;
        }
        
        .logo h1 {
            font-size: 32px;
            margin-bottom: 10px;
            color: #333;
        }
        
        .logo p {
            color: #666;
            font-size: 14px;
        }
        
        .form-group {
            margin-bottom: 20px;
        }
        
        label {
            display: block;
            margin-bottom: 8px;
            color: #333;
            font-weight: 500;
            font-size: 14px;
        }
        
        input[type="text"],
        input[type="password"] {
            width: 100%;
            padding: 12px;
            border: 1px solid #ddd;
            border-radius: 5px;
            font-size: 14px;
            transition: border-color 0.3s;
        }
        
        input[type="text"]:focus,
        input[type="password"]:focus {
            outline: none;
            border-color: #667eea;
        }
        
        button {
            width: 100%;
            padding: 12px;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            border: none;
            border-radius: 5px;
            font-size: 16px;
            font-weight: 600;
            cursor: pointer;
            transition: transform 0.2s;
        }
        
        button:hover {
            transform: translateY(-2px);
        }
        
        .error {
            background: #fee;
            color: #c33;
            padding: 12px;
            border-radius: 5px;
            margin-bottom: 20px;
            font-size: 14px;
            border: 1px solid #fcc;
        }
        
        .demo-info {
            background: #f0f4ff;
            padding: 15px;
            border-radius: 5px;
            margin-top: 30px;
            border-left: 4px solid #667eea;
        }
        
        .demo-info h3 {
            color: #667eea;
            font-size: 14px;
            margin-bottom: 8px;
        }
        
        .demo-info p {
            color: #666;
            font-size: 13px;
            margin: 5px 0;
        }
    </style>
</head>
<body>
    <div class="login-container">
        <div class="logo">
            <h1>🔐</h1>
            <h1>IT Admin Panel</h1>
            <p>Secure Access to Administration Tools</p>
        </div>
        
        {error_html}
        
        <form method="POST">
            <div class="form-group">
                <label>👤 Username:</label>
                <input type="text" id="username" name="username" required placeholder="Enter username"/>
            </div>
            
            <div class="form-group">
                <label>🔑 Password:</label>
                <input type="password" id="password" name="password" required placeholder="Enter password"/>
            </div>
            
            <button type="submit">Sign In</button>
        </form>
        
        <div class="demo-info">
            <h3>Demo Credentials:</h3>
            <p>👤 Username: <strong>admin</strong></p>
            <p>🔑 Password: <strong>admin123</strong></p>
        </div>
    </div>
</body>
</html>
"""

DASHBOARD_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Dashboard - IT Admin Panel</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: #f5f7fa;
            min-height: 100vh;
        }
        
        .navbar {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 20px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
        }}
        
        .navbar h1 {{
            font-size: 24px;
        }}
        
        .navbar a {{
            color: white;
            text-decoration: none;
            font-weight: 600;
            padding: 8px 16px;
            border-radius: 5px;
            transition: background 0.2s;
        }}
        
        .navbar a:hover {{
            background: rgba(255, 255, 255, 0.2);
        }}
        
        .container {{
            max-width: 1200px;
            margin: 0 auto;
            padding: 30px 20px;
        }}
        
        .welcome {{
            background: white;
            padding: 30px;
            border-radius: 10px;
            box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
            margin-bottom: 30px;
        }}
        
        .welcome h2 {{
            color: #333;
            margin-bottom: 10px;
        }}
        
        .welcome p {{
            color: #666;
        }}
        
        .actions-grid {{
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
            gap: 20px;
            margin-bottom: 30px;
        }}
        
        .action-card {{
            background: white;
            padding: 25px;
            border-radius: 10px;
            box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
            text-align: center;
            cursor: pointer;
            transition: transform 0.2s;
        }}
        
        .action-card:hover {{
            transform: translateY(-5px);
        }}
        
        .action-card .icon {{
            font-size: 32px;
            margin-bottom: 15px;
        }}
        
        .action-card h3 {{
            color: #333;
            margin-bottom: 10px;
        }}
        
        .action-card p {{
            color: #666;
            font-size: 14px;
            margin-bottom: 15px;
        }}
        
        .action-card a {{
            display: inline-block;
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 10px 20px;
            border-radius: 5px;
            text-decoration: none;
            font-weight: 600;
            transition: transform 0.2s;
        }}
        
        .action-card a:hover {{
            transform: scale(1.05);
        }}
        
        .status {{
            background: white;
            padding: 20px;
            border-radius: 10px;
            box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
        }}
        
        .status h3 {{
            color: #333;
            margin-bottom: 15px;
        }}
        
        .status-item {{
            padding: 10px 0;
            border-bottom: 1px solid #eee;
            display: flex;
            justify-content: space-between;
        }}
        
        .status-item:last-child {{
            border-bottom: none;
        }}
    </style>
</head>
<body>
    <div class="navbar">
        <h1>🔐 IT Admin Panel</h1>
        <div>
            <a href="/users">User Management</a>
            <a href="/logout">Logout</a>
        </div>
    </div>
    
    <div class="container">
        <div class="welcome">
            <h2>👋 Welcome to IT Admin Panel</h2>
            <p>Manage users and system administration tasks</p>
        </div>
        
        <div class="actions-grid">
            <div class="action-card">
                <div class="icon">👥</div>
                <h3>Manage Users</h3>
                <p>Create, reset passwords, and manage user accounts</p>
                <a href="/users">Go to Users</a>
            </div>
            
            <div class="action-card">
                <div class="icon">🔄</div>
                <h3>Reset Password</h3>
                <p>Reset user passwords to temporary values</p>
                <a href="/users">Reset Password</a>
            </div>
        </div>
        
        <div class="status">
            <h3>System Status</h3>
            <div class="status-item">
                <span>📊 Total Users</span>
                <strong>{total_users}</strong>
            </div>
            <div class="status-item">
                <span>✅ System Status</span>
                <strong>Operational</strong>
            </div>
        </div>
    </div>
</body>
</html>
"""

USER_MANAGEMENT_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>User Management - IT Admin Panel</title>
    <style>
        * {
            margin: 0;
            padding: 0;
            box-sizing: border-box;
        }
        
        body {
            font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
            background: #f5f7fa;
            min-height: 100vh;
        }
        
        .navbar {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 20px;
            display: flex;
            justify-content: space-between;
            align-items: center;
            box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
        }}
        
        .navbar h1 {{
            font-size: 24px;
        }}
        
        .navbar a {{
            color: white;
            text-decoration: none;
            font-weight: 600;
            padding: 8px 16px;
            border-radius: 5px;
            transition: background 0.2s;
        }}
        
        .navbar a:hover {{
            background: rgba(255, 255, 255, 0.2);
        }}
        
        .container {{
            max-width: 1200px;
            margin: 0 auto;
            padding: 30px 20px;
        }}
        
        h2 {{
            color: #333;
            margin-bottom: 20px;
        }}
        
        .section {{
            background: white;
            padding: 25px;
            border-radius: 10px;
            box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
            margin-bottom: 30px;
        }}
        
        .form-group {{
            margin-bottom: 15px;
        }}
        
        label {{
            display: block;
            margin-bottom: 8px;
            color: #333;
            font-weight: 500;
            font-size: 14px;
        }}
        
        input[type="email"],
        input[type="text"] {{
            width: 100%;
            padding: 12px;
            border: 1px solid #ddd;
            border-radius: 5px;
            font-size: 14px;
        }}
        
        input[type="email"]:focus,
        input[type="text"]:focus {{
            outline: none;
            border-color: #667eea;
        }}
        
        button {{
            background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
            color: white;
            padding: 12px 30px;
            border: none;
            border-radius: 5px;
            font-size: 14px;
            font-weight: 600;
            cursor: pointer;
            transition: transform 0.2s;
        }}
        
        button:hover {{
            transform: translateY(-2px);
        }}
        
        .success {{
            background: #efe;
            color: #3c3;
            padding: 15px;
            border-radius: 5px;
            margin-bottom: 20px;
            border: 1px solid #cfc;
        }}
        
        .info {{
            background: #fef5e7;
            color: #9a6600;
            padding: 15px;
            border-radius: 5px;
            margin-bottom: 20px;
            border: 1px solid #fde6a2;
        }}
        
        table {{
            width: 100%;
            border-collapse: collapse;
            margin-top: 20px;
        }}
        
        th {{
            background: #f5f7fa;
            padding: 12px;
            text-align: left;
            font-weight: 600;
            color: #333;
            border-bottom: 2px solid #ddd;
        }}
        
        td {{
            padding: 12px;
            border-bottom: 1px solid #eee;
        }}
        
        tr:hover {{
            background: #f9f9f9;
        }}
        
        .no-users {{
            text-align: center;
            padding: 30px;
            color: #999;
        }}
    </style>
</head>
<body>
    <div class="navbar">
        <h1>🔐 IT Admin Panel</h1>
        <div>
            <a href="/dashboard">Dashboard</a>
            <a href="/logout">Logout</a>
        </div>
    </div>
    
    <div class="container">
        <h2>👥 User Management</h2>
        
        {messages_html}
        
        <!-- Create User Section -->
        <div class="section">
            <h3>➕ Create New User</h3>
            <form method="POST" action="/users/create" style="margin-top: 20px;">
                <div class="form-group">
                    <label>Email Address:</label>
                    <input type="email" name="email" required placeholder="user@example.com">
                </div>
                <button type="submit">Create User</button>
            </form>
        </div>
        
        <!-- Reset Password Section -->
        <div class="section">
            <h3>🔄 Reset Password</h3>
            <form method="POST" action="/users/reset-password" style="margin-top: 20px;">
                <div class="form-group">
                    <label>User Email:</label>
                    <input type="email" id="reset_email" name="email" required placeholder="user@example.com">
                </div>
                <button type="submit">🔄 Reset Password</button>
            </form>
        </div>
        
        <!-- List Users Section -->
        <div class="section">
            <h3>📋 List Users</h3>
            {users_table_html}
        </div>
    </div>
</body>
</html>
"""

# ============================================================================
# FASTAPI APP
# ============================================================================

app = FastAPI(title="IT Admin Panel")


@app.get("/", response_class=HTMLResponse)
async def login_page(request: Request):
    """Display login page"""
    error_html = ""
    if request.query_params.get("error"):
        error_msg = request.query_params.get("error")
        error_html = f'<div class="error">❌ {error_msg}</div>'
    
    return LOGIN_PAGE_TEMPLATE.format(error_html=error_html)


@app.post("/", response_class=HTMLResponse)
async def login(username: str = Form(...), password: str = Form(...)):
    """Handle login"""
    # Simple demo authentication
    if username == "admin" and password == "admin123":
        session_token = secrets.token_urlsafe(32)
        logged_in_users.add(session_token)
        
        response = RedirectResponse(url="/dashboard", status_code=303)
        response.set_cookie("session", session_token, httponly=True)
        return response
    
    return RedirectResponse(url="/?error=Invalid credentials", status_code=303)


def is_logged_in(request: Request) -> bool:
    """Check if user is logged in"""
    session = request.cookies.get("session")
    return session in logged_in_users if session else False


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    """Display dashboard"""
    if not is_logged_in(request):
        return RedirectResponse(url="/", status_code=303)
    
    return DASHBOARD_TEMPLATE.format(total_users=len(users))


@app.get("/users", response_class=HTMLResponse)
async def users_page(request: Request):
    """Display user management page"""
    if not is_logged_in(request):
        return RedirectResponse(url="/", status_code=303)
    
    messages_html = ""
    
    # Success message handling
    if request.query_params.get("success") == "user_created":
        messages_html = '<div class="success">✅ User created successfully!</div>'
    elif request.query_params.get("success") == "password_reset":
        messages_html = '<div class="success">✅ Password successfully reset to: <strong>NewPassword123!</strong></div>'
    
    # Build users table
    if users:
        rows = ""
        for i, user in enumerate(users, 1):
            rows += f"""
            <tr>
                <td>{i}</td>
                <td>{user['email']}</td>
                <td>{user.get('temp_password', 'N/A')}</td>
            </tr>
            """
        users_table_html = f"""
        <table>
            <th>#</th>
            <th>Email</th>
            <th>Temp Password</th>
            {rows}
        </table>
        """
    else:
        users_table_html = '<div class="no-users">No users created yet</div>'
    
    return USER_MANAGEMENT_TEMPLATE.format(
        messages_html=messages_html,
        users_table_html=users_table_html
    )


@app.post("/users/create", response_class=HTMLResponse)
async def create_user(request: Request, email: str = Form(...)):
    """Create a new user"""
    if not is_logged_in(request):
        return RedirectResponse(url="/", status_code=303)
    
    # Check if user exists
    for user in users:
        if user["email"] == email:
            return RedirectResponse(url="/users?error=User already exists", status_code=303)
    
    # Create user with temp password
    temp_password = "NewPassword123!"
    users.append({"email": email, "temp_password": temp_password})
    
    logger.info(f"✅ Created user: {email}")
    return RedirectResponse(url="/users?success=user_created", status_code=303)


@app.post("/users/reset-password", response_class=HTMLResponse)
async def reset_password(request: Request, email: str = Form(...)):
    """Reset user password"""
    if not is_logged_in(request):
        return RedirectResponse(url="/", status_code=303)
    
    # Find user
    for user in users:
        if user["email"] == email:
            user["temp_password"] = "NewPassword123!"
            logger.info(f"🔄 Reset password for: {email}")
            return RedirectResponse(url="/users?success=password_reset", status_code=303)
    
    # User not found
    return RedirectResponse(url="/users?error=User not found", status_code=303)


@app.get("/logout")
async def logout(request: Request):
    """Handle logout"""
    session = request.cookies.get("session")
    if session in logged_in_users:
        logged_in_users.discard(session)
    
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie("session")
    return response


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
import secrets

app = FastAPI()

# In-memory storage
users = []  # List of {"email": "...", "password": "..."}
logged_in_users = set()  # Track logged-in sessions using username as simple identifier

def is_logged_in(request: Request) -> bool:
    """Check if user is logged in based on session"""
    session_token = request.cookies.get("session_token")
    return session_token in logged_in_users if session_token else False


@app.get("/", response_class=HTMLResponse)
async def login_page(request: Request):
    """Login page with improved UI"""
    # Redirect to dashboard if already logged in
    if is_logged_in(request):
        return RedirectResponse(url="/dashboard", status_code=303)
    
    error_msg = ""
    error_param = request.query_params.get("error", None)
    if error_param == "invalid_credentials":
        error_msg = '<div style="color: #d32f2f; background-color: #ffebee; padding: 12px; border-radius: 4px; margin-bottom: 20px; border-left: 4px solid #d32f2f;">❌ Invalid username or password. Try: admin / admin123</div>'
    elif error_param == "invalid":
        error_msg = '<div style="color: #d32f2f; background-color: #ffebee; padding: 12px; border-radius: 4px; margin-bottom: 20px; border-left: 4px solid #d32f2f;">❌ Please enter both username and password</div>'
    
    return f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>IT Admin Panel - Login</title>
        <style>
            * {{
                margin: 0;
                padding: 0;
                box-sizing: border-box;
            }}
            
            body {{
                font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                min-height: 100vh;
                display: flex;
                justify-content: center;
                align-items: center;
                padding: 20px;
            }}
            
            .container {{
                background: white;
                border-radius: 10px;
                box-shadow: 0 10px 40px rgba(0, 0, 0, 0.2);
                width: 100%;
                max-width: 420px;
                padding: 40px;
            }}
            
            .header {{
                text-align: center;
                margin-bottom: 30px;
            }}
            
            .logo {{
                font-size: 32px;
                margin-bottom: 10px;
            }}
            
            h1 {{
                color: #333;
                font-size: 28px;
                margin-bottom: 10px;
            }}
            
            .subtitle {{
                color: #666;
                font-size: 14px;
            }}
            
            .form-group {{
                margin-bottom: 20px;
            }}
            
            label {{
                display: block;
                margin-bottom: 8px;
                color: #333;
                font-weight: 500;
                font-size: 14px;
            }}
            
            input {{
                width: 100%;
                padding: 12px;
                border: 2px solid #e0e0e0;
                border-radius: 6px;
                font-size: 14px;
                transition: border-color 0.3s;
                font-family: inherit;
            }}
            
            input:focus {{
                outline: none;
                border-color: #667eea;
                box-shadow: 0 0 0 3px rgba(102, 126, 234, 0.1);
            }}
            
            button {{
                width: 100%;
                padding: 12px;
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                color: white;
                border: none;
                border-radius: 6px;
                font-size: 16px;
                font-weight: 600;
                cursor: pointer;
                transition: transform 0.2s, box-shadow 0.2s;
                margin-top: 10px;
            }}
            
            button:hover {{
                transform: translateY(-2px);
                box-shadow: 0 5px 20px rgba(102, 126, 234, 0.3);
            }}
            
            button:active {{
                transform: translateY(0);
            }}
            
            .credentials {{
                background-color: #f5f5f5;
                border-radius: 6px;
                padding: 15px;
                margin-top: 25px;
                font-size: 13px;
                color: #666;
            }}
            
            .credentials strong {{
                color: #333;
            }}
            
            .credentials p {{
                margin-bottom: 8px;
            }}
            
            .credentials p:last-child {{
                margin-bottom: 0;
            }}
            
            .icon {{
                margin-right: 6px;
            }}
        </style>
    </head>
    <body>
        <div class="container">
            <div class="header">
                <div class="logo">🔐</div>
                <h1>IT Admin Panel</h1>
                <p class="subtitle">Secure Access to Administration Tools</p>
            </div>
            
            {error_msg}
            
            <form method="post" action="/">
                <div class="form-group">
                    <label for="username"><span class="icon">👤</span>Username:</label>
                    <input type="text" id="username" name="username" placeholder="Enter username" required autofocus>
                </div>
                
                <div class="form-group">
                    <label for="password"><span class="icon">🔑</span>Password:</label>
                    <input type="password" id="password" name="password" placeholder="Enter password" required>
                </div>
                
                <button type="submit">Sign In</button>
            </form>
            
            <div class="credentials">
                <p><strong>Demo Credentials:</strong></p>
                <p>👤 <strong>Username:</strong> admin</p>
                <p>🔑 <strong>Password:</strong> admin123</p>
            </div>
        </div>
    </body>
    </html>
    """


@app.post("/", response_class=HTMLResponse)
async def login_submit(username: str = Form(...), password: str = Form(...)):
    """Handle login submission with password validation"""
    # Simple authentication - validate username and password
    if not username or not password or len(username.strip()) == 0 or len(password.strip()) == 0:
        return RedirectResponse(url="/?error=invalid", status_code=303)
    
    # Default admin credentials
    if username == "admin" and password == "admin123":
        # Create session
        session_token = secrets.token_urlsafe(32)
        logged_in_users.add(session_token)
        
        response = RedirectResponse(url="/dashboard", status_code=303)
        response.set_cookie(key="session_token", value=session_token)
        return response
    
    # Invalid credentials
    return RedirectResponse(url="/?error=invalid_credentials", status_code=303)


@app.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request):
    """Dashboard page with improved UI"""
    if not is_logged_in(request):
        return RedirectResponse(url="/", status_code=303)
    
    return """
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>Dashboard - IT Admin Panel</title>
        <style>
            * {
                margin: 0;
                padding: 0;
                box-sizing: border-box;
            }
            
            body {
                font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                background-color: #f5f7fa;
                min-height: 100vh;
            }
            
            .navbar {
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                color: white;
                padding: 20px 30px;
                box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
                display: flex;
                justify-content: space-between;
                align-items: center;
            }
            
            .navbar h1 {
                font-size: 24px;
                display: flex;
                align-items: center;
                gap: 12px;
            }
            
            .navbar-actions {
                display: flex;
                gap: 15px;
            }
            
            .navbar-actions a {
                text-decoration: none;
                padding: 8px 16px;
                border-radius: 6px;
                background: rgba(255, 255, 255, 0.2);
                color: white;
                font-size: 14px;
                transition: all 0.3s;
            }
            
            .navbar-actions a:hover {
                background: rgba(255, 255, 255, 0.3);
            }
            
            .container {
                max-width: 1200px;
                margin: 0 auto;
                padding: 40px 20px;
            }
            
            .welcome-card {
                background: white;
                border-radius: 10px;
                padding: 30px;
                margin-bottom: 30px;
                box-shadow: 0 2px 10px rgba(0, 0, 0, 0.05);
            }
            
            .welcome-card h2 {
                color: #333;
                margin-bottom: 10px;
            }
            
            .welcome-card p {
                color: #666;
                line-height: 1.6;
            }
            
            .action-grid {
                display: grid;
                grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
                gap: 20px;
                margin-bottom: 30px;
            }
            
            .action-card {
                background: white;
                border-radius: 10px;
                padding: 25px;
                box-shadow: 0 2px 10px rgba(0, 0, 0, 0.05);
                text-decoration: none;
                transition: all 0.3s;
                border-top: 4px solid #667eea;
            }
            
            .action-card:hover {
                transform: translateY(-5px);
                box-shadow: 0 10px 25px rgba(0, 0, 0, 0.1);
            }
            
            .action-card .icon {
                font-size: 40px;
                margin-bottom: 15px;
                display: inline-block;
            }
            
            .action-card h3 {
                color: #333;
                margin-bottom: 8px;
                font-size: 18px;
            }
            
            .action-card p {
                color: #666;
                font-size: 14px;
                line-height: 1.5;
            }
            
            .status-box {
                background: white;
                border-radius: 10px;
                padding: 20px;
                box-shadow: 0 2px 10px rgba(0, 0, 0, 0.05);
            }
            
            .status-box h3 {
                color: #333;
                margin-bottom: 15px;
            }
            
            .status-item {
                display: flex;
                justify-content: space-between;
                padding: 10px 0;
                border-bottom: 1px solid #eee;
            }
            
            .status-item:last-child {
                border-bottom: none;
            }
            
            .status-label {
                color: #666;
            }
            
            .status-value {
                color: #667eea;
                font-weight: 600;
            }
        </style>
    </head>
    <body>
        <div class="navbar">
            <h1>🏢 IT Admin Dashboard</h1>
            <div class="navbar-actions">
                <a href="/users">📋 User Management</a>
                <a href="/logout">🚪 Logout</a>
            </div>
        </div>
        
        <div class="container">
            <div class="welcome-card">
                <h2>👋 Welcome to IT Admin Panel</h2>
                <p>Manage users, reset passwords, and administer your system from this centralized dashboard. Use the navigation below to access different administration tools.</p>
            </div>
            
            <div class="action-grid">
                <a href="/users" class="action-card">
                    <div class="icon">👥</div>
                    <h3>User Management</h3>
                    <p>Create new users, reset passwords, and manage existing user accounts</p>
                </a>
                
                <div class="action-card" style="opacity: 0.6;">
                    <div class="icon">⚙️</div>
                    <h3>Settings</h3>
                    <p>Configure system settings and preferences (Coming Soon)</p>
                </div>
                
                <div class="action-card" style="opacity: 0.6;">
                    <div class="icon">📊</div>
                    <h3>Reports</h3>
                    <p>View system statistics and audit logs (Coming Soon)</p>
                </div>
            </div>
            
            <div class="status-box">
                <h3>📈 System Status</h3>
                <div class="status-item">
                    <span class="status-label">Total Users:</span>
                    <span class="status-value">Active</span>
                </div>
                <div class="status-item">
                    <span class="status-label">System Status:</span>
                    <span class="status-value" style="color: #4caf50;">✓ Online</span>
                </div>
                <div class="status-item">
                    <span class="status-label">Last Update:</span>
                    <span class="status-value">Just now</span>
                </div>
            </div>
        </div>
    </body>
    </html>
    """


@app.get("/logout", response_class=HTMLResponse)
async def logout(request: Request):
    """Handle logout"""
    session_token = request.cookies.get("session_token")
    if session_token in logged_in_users:
        logged_in_users.remove(session_token)
    
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie(key="session_token")
    return response


@app.get("/users", response_class=HTMLResponse)
async def user_management(request: Request):
    """User management page with improved UI"""
    if not is_logged_in(request):
        return RedirectResponse(url="/", status_code=303)
    
    # Check for success message
    success_msg = ""
    success_param = request.query_params.get("success", None)
    if success_param == "password_reset":
        success_msg = '<div style="color: #2e7d32; background-color: #e8f5e9; padding: 15px; border-radius: 6px; margin-bottom: 20px; border-left: 4px solid #4caf50;">✅ Password successfully reset to: NewPassword123!</div>'
    elif success_param == "user_created":
        success_msg = '<div style="color: #2e7d32; background-color: #e8f5e9; padding: 15px; border-radius: 6px; margin-bottom: 20px; border-left: 4px solid #4caf50;">✅ User successfully created with temporary password: NewPassword123!</div>'
    
    # Build user list HTML
    user_list_html = ""
    if users:
        user_list_html = "<table style='width: 100%; border-collapse: collapse;'>"
        user_list_html += "<thead><tr style='background-color: #f5f5f5;'><th style='padding: 12px; text-align: left; border-bottom: 2px solid #e0e0e0;'>Email</th><th style='padding: 12px; text-align: left; border-bottom: 2px solid #e0e0e0;'>Status</th></tr></thead>"
        user_list_html += "<tbody>"
        for user in users:
            user_list_html += f"<tr style='border-bottom: 1px solid #e0e0e0;'><td style='padding: 12px;'>{user['email']}</td><td style='padding: 12px;'><span style='background-color: #4caf50; color: white; padding: 4px 8px; border-radius: 4px; font-size: 12px;'>Active</span></td></tr>"
        user_list_html += "</tbody></table>"
    else:
        user_list_html = "<div style='background-color: #fff3cd; padding: 15px; border-radius: 6px; border-left: 4px solid #ffc107;'>ℹ️ No users created yet. Create your first user using the form above.</div>"
    
    return f"""
    <!DOCTYPE html>
    <html lang="en">
    <head>
        <meta charset="UTF-8">
        <meta name="viewport" content="width=device-width, initial-scale=1.0">
        <title>User Management - IT Admin Panel</title>
        <style>
            * {{
                margin: 0;
                padding: 0;
                box-sizing: border-box;
            }}
            
            body {{
                font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
                background-color: #f5f7fa;
                min-height: 100vh;
            }}
            
            .navbar {{
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                color: white;
                padding: 20px 30px;
                box-shadow: 0 2px 10px rgba(0, 0, 0, 0.1);
                display: flex;
                justify-content: space-between;
                align-items: center;
            }}
            
            .navbar h1 {{
                font-size: 24px;
                display: flex;
                align-items: center;
                gap: 12px;
            }}
            
            .navbar-actions {{
                display: flex;
                gap: 15px;
            }}
            
            .navbar-actions a {{
                text-decoration: none;
                padding: 8px 16px;
                border-radius: 6px;
                background: rgba(255, 255, 255, 0.2);
                color: white;
                font-size: 14px;
                transition: all 0.3s;
            }}
            
            .navbar-actions a:hover {{
                background: rgba(255, 255, 255, 0.3);
            }}
            
            .container {{
                max-width: 1200px;
                margin: 0 auto;
                padding: 40px 20px;
            }}
            
            .section {{
                background: white;
                border-radius: 10px;
                padding: 25px;
                margin-bottom: 25px;
                box-shadow: 0 2px 10px rgba(0, 0, 0, 0.05);
            }}
            
            .section h2 {{
                color: #333;
                margin-bottom: 20px;
                font-size: 20px;
                border-bottom: 2px solid #667eea;
                padding-bottom: 10px;
            }}
            
            .form-group {{
                margin-bottom: 15px;
            }}
            
            label {{
                display: block;
                margin-bottom: 8px;
                color: #333;
                font-weight: 500;
                font-size: 14px;
            }}
            
            input {{
                width: 100%;
                max-width: 300px;
                padding: 10px;
                border: 2px solid #e0e0e0;
                border-radius: 6px;
                font-size: 14px;
                transition: border-color 0.3s;
                font-family: inherit;
            }}
            
            input:focus {{
                outline: none;
                border-color: #667eea;
                box-shadow: 0 0 0 3px rgba(102, 126, 234, 0.1);
            }}
            
            button {{
                background: linear-gradient(135deg, #667eea 0%, #764ba2 100%);
                color: white;
                border: none;
                padding: 10px 20px;
                border-radius: 6px;
                cursor: pointer;
                font-size: 14px;
                font-weight: 600;
                transition: all 0.3s;
            }}
            
            button:hover {{
                transform: translateY(-2px);
                box-shadow: 0 5px 15px rgba(102, 126, 234, 0.3);
            }}
            
            button:active {{
                transform: translateY(0);
            }}
            
            .form-row {{
                display: flex;
                gap: 20px;
                align-items: flex-end;
            }}
            
            .form-row .form-group {{
                margin-bottom: 0;
            }}
            
            .users-list {{
                margin-top: 20px;
            }}
            
            .back-link {{
                text-decoration: none;
                color: white;
                padding: 8px 16px;
                border-radius: 6px;
                background: rgba(255, 255, 255, 0.2);
                transition: all 0.3s;
            }}
            
            .back-link:hover {{
                background: rgba(255, 255, 255, 0.3);
            }}
        </style>
    </head>
    <body>
        <div class="navbar">
            <h1>📋 User Management</h1>
            <div class="navbar-actions">
                <a href="/dashboard">← Back to Dashboard</a>
                <a href="/logout">🚪 Logout</a>
            </div>
        </div>
        
        <div class="container">
            {success_msg}
            <div class="section">
                <h2>👤 Create New User</h2>
                <form method="post" action="/users/create">
                    <div class="form-row">
                        <div class="form-group">
                            <label for="email">Email Address:</label>
                            <input type="email" id="email" name="email" placeholder="user@example.com" required>
                        </div>
                        <button type="submit">➕ Create User</button>
                    </div>
                </form>
            </div>
            
            <div class="section">
                <h2>🔑 Reset Password</h2>
                <form method="post" action="/users/reset-password">
                    <div class="form-row">
                        <div class="form-group">
                            <label for="reset_email">Email Address:</label>
                            <input type="email" id="reset_email" name="email" placeholder="user@example.com" required>
                        </div>
                        <button type="submit">🔄 Reset Password</button>
                    </div>
                </form>
            </div>
            
            <div class="section">
                <h2>📊 User List</h2>
                <div class="users-list">
                    {user_list_html}
                </div>
            </div>
        </div>
    </body>
    </html>
    """


@app.post("/users/create", response_class=HTMLResponse)
async def create_user(request: Request, email: str = Form(...)):
    """Create a new user"""
    if not is_logged_in(request):
        return RedirectResponse(url="/", status_code=303)
    
    # Check if user already exists
    if any(user["email"] == email for user in users):
        # User already exists, just redirect back
        return RedirectResponse(url="/users", status_code=303)
    
    # Create user with temporary password
    new_user = {
        "email": email,
        "password": "TempPassword123!"
    }
    users.append(new_user)
    
    return RedirectResponse(url="/users?success=user_created", status_code=303)


@app.post("/users/reset-password", response_class=HTMLResponse)
async def reset_password(request: Request, email: str = Form(...)):
    """Reset password for existing user"""
    if not is_logged_in(request):
        return RedirectResponse(url="/", status_code=303)
    
    # Find user
    user = next((u for u in users if u["email"] == email), None)
    
    if user:
        # Reset password to new temporary one
        user["password"] = "NewPassword123!"
        return RedirectResponse(url="/users?success=password_reset", status_code=303)
    
    # Always redirect back regardless (don't expose if user exists or not)
    return RedirectResponse(url="/users", status_code=303)


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8000)
