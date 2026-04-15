"""
OBSERVATION-DRIVEN IT SUPPORT AGENT - Adaptive UI Automation

Key Features:
1. Observation-driven decision making: observe → think → act
2. No pre-planning: adapts to actual UI structure dynamically
3. Prevents hallucinations: LLM only suggests visible buttons/fields
4. Tracks action history to detect and prevent loops
5. Human-like behavior: reads screen before taking action
6. Adaptive recovery: navigates back on repeated failures
"""

import asyncio
import logging
import re
import os
from typing import Optional
from playwright.async_api import async_playwright, Browser, Page
from groq import Groq
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Configuration
GROQ_API_KEY = os.getenv('GROQ_API_KEY')
if not GROQ_API_KEY:
    raise ValueError("❌ GROQ_API_KEY not found in .env file. Please add it.")

GROQ_MODEL = "llama-3.3-70b-versatile"
BROWSER_HEADLESS = False
BACKEND_URL = "http://127.0.0.1:8000"


class ActionRegistry:
    """Tracks action history to detect repeated failures and prevent loops"""
    
    def __init__(self, max_repetitions: int = 3):
        self.history = []
        self.max_repetitions = max_repetitions
    
    def record(self, action: str, success: bool):
        """Record an action attempt"""
        self.history.append({"action": action, "success": success})
    
    def should_skip(self, action: str) -> bool:
        """Check if action has failed multiple times consecutively"""
        if len(self.history) < self.max_repetitions:
            return False
        
        recent = [h["action"] for h in self.history[-self.max_repetitions:]]
        return all(act == action for act in recent)
    
    def detect_loop(self) -> bool:
        """Detect if we're stuck in a loop"""
        if len(self.history) < 6:
            return False
        
        recent_6 = self.history[-6:]
        last_3 = recent_6[-3:]
        
        first_3_actions = [h["action"] for h in recent_6[:3]]
        last_3_actions = [h["action"] for h in last_3]
        
        return first_3_actions == last_3_actions
    
    def get_last_action(self) -> Optional[str]:
        """Get the last recorded action"""
        return self.history[-1]["action"] if self.history else None


class AgentState:
    """Tracks agent state to prevent redundant actions"""
    
    def __init__(self):
        self.current_url = None
        self.filled_fields = {}
        self.clicked_buttons = set()
    
    def update_url(self, url: str):
        self.current_url = url
    
    def record_fill(self, field: str, value: str):
        self.filled_fields[field] = value
    
    def record_click(self, button: str):
        self.clicked_buttons.add(button)
    
    def was_clicked(self, button: str) -> bool:
        return button in self.clicked_buttons


def extract_email(task: str) -> str:
    """Extract email from task description"""
    email_pattern = r'([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})'
    matches = re.findall(email_pattern, task)
    return matches[0] if matches else "user@example.com"


def extract_username(task: str) -> str:
    """Extract username from task description"""
    task_lower = task.lower()
    patterns = [
        r"for\s+(\w+)",
        r"user\s+(\w+)",
        r"username\s+(\w+)",
        r"(\w+)\s+account",
    ]
    
    for pattern in patterns:
        match = re.search(pattern, task_lower)
        if match:
            username = match.group(1)
            if username not in ["the", "a", "an", "user", "admin", "account"]:
                return username
    
    return "admin" if "admin" in task_lower else "user"


def detect_task_type(task: str) -> str:
    """Detect task type from description"""
    task_lower = task.lower()
    
    if "create" in task_lower and "user" in task_lower:
        return "create_user"
    elif "reset" in task_lower and "password" in task_lower:
        return "reset_password"
    elif "show" in task_lower and "user" in task_lower:
        return "show_users"
    elif "list" in task_lower and "user" in task_lower:
        return "show_users"
    elif "logout" in task_lower or "log out" in task_lower:
        return "logout"
    else:
        return "create_user"


def get_task_specific_rules(task_type: str, target_email: Optional[str] = None, target_username: Optional[str] = None) -> str:
    """Generate task-specific rules for the LLM"""
    if task_type == "create_user":
        return f"""
TASK-SPECIFIC RULES:
- Navigate to User Management page
- Click "Create User" or "Add User" button
- Fill email field with: {target_email or 'user@example.com'}
- Click "Create User" button
- Verify the new user appears in the list with the email {target_email or 'user@example.com'}
- When you see the user in the list with that email, declare task_complete()
"""
    elif task_type == "reset_password":
        return f"""
TASK-SPECIFIC RULES:
- Navigate to User Management page
- If no users shown, CREATE a user first, then proceed with reset
- Look for a "Reset Password" button or form for user: {target_username or 'admin'}
- Click it to reset password
- Verify success message shows password was reset
- When you see success confirmation, declare task_complete()
"""
    elif task_type == "logout":
        return """
TASK-SPECIFIC RULES:
- Look for a "Logout" or "Sign Out" button
- Click it
- Verify you're back at the login page
- When on login page, declare task_complete()
"""
    elif task_type == "show_users":
        return """
TASK-SPECIFIC RULES:
- Navigate to User Management/List Users page
- Verify the user list is displayed
- When you see the user list table, declare task_complete()
"""
    return ""


SYSTEM_PROMPT = """You are an IT Support Automation Agent. Your job is to automate repetitive IT admin tasks by interacting with a web interface.

KEY ABILITIES:
1. Observe the current page state and identify ALL clickable elements
2. Make decisions based ONLY on what you see (prevent hallucinations)
3. Execute actions: navigate, fill_input, click_button
4. Track your progress and avoid repeating actions

INTERACTION MODE:
You operate in cycles:
1. OBSERVE: You receive page state with all visible elements
2. THINK: You decide the best next action
3. ACT: You execute exactly ONE action
4. The result comes back and you observe again

RULES:
- Never assume elements exist - only use what's shown in CLICKABLE ELEMENTS
- If a field is shown, try to fill it with relevant data
- Always read the page carefully before clicking
- Keep actions simple and direct
- Don't ask questions - just execute
"""

DECISION_PROMPT = """You are analyzing a web page to complete an IT support task.

RESPONSE FORMAT:
Respond with EXACTLY ONE action in this format:
ACTION: [instruction]

Valid instruction formats:
- navigate(http://example.com) - goes to a URL
- fill_input("field label", "value") - fills an input field
- click_button("button text") - clicks a button
- task_complete() - declare the task done

IMPORTANT:
1. READ the page content and clickable elements carefully
2. DECIDE what to do next to progress toward the task
3. RESPOND with only ONE action
4. Actions are case-sensitive
5. Use button text EXACTLY as shown in CLICKABLE ELEMENTS

You will receive the page state after each action. Step by step is fine."""


class ITSupportAgent:
    """Observation-driven IT Support Agent with adaptive UI interaction"""
    
    def __init__(self, task: str, step_delay: float = 2.0):
        self.client = Groq(api_key=GROQ_API_KEY)
        self.browser: Optional[Browser] = None
        self.page: Optional[Page] = None
        self.task = task
        self.task_complete = False
        self.max_steps = 50
        self.step_count = 0
        self.step_delay = step_delay
        self.registry = ActionRegistry(max_repetitions=3)
        self.state = AgentState()
        
        # Detect task type and extract parameters
        self.task_type = detect_task_type(task)
        self.target_email = None
        self.target_username = None
        
        if self.task_type == "create_user":
            self.target_email = extract_email(task)
        elif self.task_type == "reset_password":
            self.target_username = extract_username(task)
        
        logger.info(f"✅ Initialized Observation-Driven Agent (Task Type: {self.task_type})")
    
    async def init_browser(self):
        """Initialize the browser"""
        logger.info("Initializing browser...")
        playwright = await async_playwright().start()
        self.browser = await playwright.chromium.launch(headless=BROWSER_HEADLESS)
        self.page = await self.browser.new_page()
        logger.info("✅ Browser initialized")

    async def close_browser(self):
        """Close browser"""
        if self.browser:
            await self.browser.close()
            logger.info("🔌 Browser closed")

    async def get_page_state(self) -> str:
        """Get current page state - detect ALL clickable elements"""
        try:
            assert self.page is not None
            current_url = self.page.url
            visible_text = await self.page.evaluate("() => document.body.innerText")
            
            # Get ALL clickable elements
            clickables = await self.page.evaluate("""() => {
                const elements = [];
                
                // Get buttons
                try {
                    Array.from(document.querySelectorAll('button')).forEach(el => {
                        if (el.offsetParent !== null && el.innerText && el.innerText.trim()) {
                            elements.push({type: 'button', text: el.innerText.trim()});
                        }
                    });
                } catch(e) {}
                
                // Get links
                try {
                    Array.from(document.querySelectorAll('a')).forEach(el => {
                        if (el.offsetParent !== null) {
                            const text = el.innerText?.trim() || el.textContent?.trim() || el.getAttribute('aria-label')?.trim() || '';
                            if (text && text.length > 0) {
                                elements.push({type: 'link', text: text});
                            }
                        }
                    });
                } catch(e) {}
                
                // Get divs/elements with onclick
                try {
                    Array.from(document.querySelectorAll('[onclick], [role="button"]')).forEach(el => {
                        if (el.offsetParent !== null && el.innerText && el.innerText.trim()) {
                            elements.push({type: 'clickable', text: el.innerText.trim()});
                        }
                    });
                } catch(e) {}
                
                const seen = new Set();
                return elements.filter(e => e.text && e.text.length > 1 && !seen.has(e.text.toLowerCase()) && seen.add(e.text.toLowerCase()) && true);
            }""")
            
            # Get VISIBLE input fields
            inputs = await self.page.evaluate("""() => {
                return Array.from(document.querySelectorAll('input')).filter(inp => {
                    const style = window.getComputedStyle(inp);
                    const isVisible = style.display !== 'none' && style.visibility !== 'hidden' && inp.offsetParent !== null;
                    const isHidden = inp.type === 'hidden';
                    return isVisible && !isHidden;
                }).map(inp => {
                    let labelText = '';
                    if (inp.id) {
                        const label = document.querySelector(`label[for="${inp.id}"]`);
                        if (label) labelText = label.innerText?.trim() || '';
                    }
                    if (!labelText) {
                        const parentLabel = inp.closest('label');
                        if (parentLabel) labelText = parentLabel.innerText?.trim() || '';
                    }
                    
                    return {
                        placeholder: inp.placeholder || inp.name || inp.id || 'unknown',
                        type: inp.type,
                        value: inp.value,
                        name: inp.name,
                        id: inp.id,
                        label: labelText
                    }
                })
            }""")
            
            # Build input field description
            input_descriptions = []
            for inp in inputs:
                field_id = f" [id: {inp['id']}]" if inp['id'] else ""
                field_label = f" ({inp['label']})" if inp['label'] else ""
                placeholder = inp['placeholder'] or inp['name'] or 'unknown'
                input_descriptions.append(f"  • {placeholder}{field_label}{field_id} = '{inp['value']}'")
            
            page_info = f"""
👁️  AGENT OBSERVES:
URL: {current_url}

🖱️ CLICKABLE ELEMENTS:
{chr(10).join([f'  • {c["type"]}: "{c["text"]}"' for c in clickables[:15]]) if clickables else '  (none)'}

📝 INPUT FIELDS:
{chr(10).join(input_descriptions) if input_descriptions else '  (none)'}

📄 PAGE CONTENT (first 800 chars):
{visible_text[:800]}"""
            
            return page_info
        except Exception as e:
            logger.error(f"Error in get_page_state: {str(e)}")
            return "Error reading page state"

    async def check_task_completion(self) -> bool:
        """Check if task has been completed"""
        try:
            assert self.page is not None
            page_text = await self.page.evaluate("() => document.body.innerText")
            current_url = self.page.url
            
            if self.task_type == "create_user":
                has_user = self.target_email in page_text
                has_list = "List Users" in page_text or "User Management" in page_text
                if has_user and has_list:
                    logger.info(f"✅ SUCCESS VERIFICATION: User '{self.target_email}' successfully created!")
                    return True
                return False
            
            elif self.task_type == "reset_password":
                is_on_users_page = "/users" in current_url
                
                success_patterns = [
                    r"password\s+successfully\s+reset",
                    r"successfully\s+reset.*newpassword",
                    r"reset.*successful",
                    r"password.*changed",
                ]
                
                has_success = any(
                    re.search(pattern, page_text.lower()) 
                    for pattern in success_patterns
                )
                
                if is_on_users_page and has_success:
                    logger.info(f"✅ SUCCESS VERIFICATION: Password successfully reset!")
                    return True
                
                return False
            
            elif self.task_type == "logout":
                if "/login" in current_url or ("Admin Panel" in page_text and "Login" in page_text):
                    logger.info("✅ SUCCESS VERIFICATION: Successfully logged out!")
                    return True
                return False
            
            elif self.task_type == "show_users":
                if "List Users" in page_text or ("User Management" in page_text and "Create User" in page_text):
                    logger.info("✅ SUCCESS VERIFICATION: User list displayed!")
                    return True
                return False
            
            else:
                return False
                
        except Exception as e:
            logger.error(f"Error verifying task completion: {str(e)}")
            return False

    async def navigate(self, url: str) -> bool:
        """Navigate to a URL"""
        try:
            assert self.page is not None
            await self.page.goto(url, wait_until="networkidle", timeout=10000)
            await asyncio.sleep(0.5)
            self.state.update_url(self.page.url)
            logger.info(f"✓ Navigated to: {self.page.url}")
            return True
        except Exception as e:
            logger.warning(f"Could not navigate: {str(e)}")
            return False

    async def _smart_fill(self, label: str, value: str) -> bool:
        """Smart input filling"""
        try:
            assert self.page is not None
            label = label.strip().strip('"\'')
            value = value.strip().strip('"\'')
            
            logger.debug(f"Attempting to fill field '{label}' with value: '{value}'")
            
            # Try by placeholder or name
            input_field = self.page.locator(f"input[placeholder*='{label}'], input[name*='{label.lower()}']")
            if await input_field.count() > 0:
                await input_field.first.click()
                await asyncio.sleep(0.2)
                await input_field.first.fill(value)
                await asyncio.sleep(0.3)
                self.state.record_fill(label, value)
                logger.info(f"✓ Filled {label}: {value}")
                return True
            
            logger.warning(f"Input field '{label}' not found")
            return False
        except Exception as e:
            logger.warning(f"Could not fill input: {str(e)}")
            return False

    async def _smart_click(self, text: str) -> bool:
        """Smart button click with fallbacks"""
        try:
            assert self.page is not None
            text = text.strip()
            if not text:
                logger.warning("Empty text provided for click")
                return False
            
            logger.debug(f"Attempting to click element with text: '{text}'")
            
            page = self.page
            strategies = [
                ("button text", lambda: page.click(f"button:has-text('{text}')")),
                ("link text", lambda: page.click(f"a:has-text('{text}')")),
                ("[role='button']", lambda: page.click(f"[role='button']:has-text('{text}')")),
                ("[onclick]", lambda: page.click(f"*:is(button,a,div,[onclick]):has-text('{text}')")),
            ]
            
            for strategy_name, strategy_func in strategies:
                try:
                    logger.debug(f"  Trying strategy: {strategy_name}")
                    await strategy_func()
                    await asyncio.sleep(0.3)
                    logger.info(f"✓ Clicked: {text} (via {strategy_name})")
                    self.state.record_click(text)
                    return True
                except Exception as e:
                    logger.debug(f"    Strategy '{strategy_name}' failed: {str(e)}")
                    continue
            
            logger.warning(f"✗ Could not find clickable element with text: '{text}'")
            return False
            
        except Exception as e:
            logger.error(f"Error in _smart_click: {str(e)}")
            return False

    async def decide_next_action(self, page_state: str) -> str:
        """Decide next action using LLM"""
        logger.info("🧠 Analyzing observation... Deciding next action...")
        
        task_rules = get_task_specific_rules(self.task_type, self.target_email, self.target_username)
        
        enhanced_prompt = f"""{DECISION_PROMPT}

TASK: {self.task}
TASK TYPE: {self.task_type.upper().replace('_', ' ')}

{page_state}

{task_rules}

What is the NEXT SINGLE ACTION?"""
        
        try:
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: self.client.chat.completions.create(
                    model=GROQ_MODEL,
                    messages=[{"role": "user", "content": enhanced_prompt}],
                    temperature=0.4,
                    max_tokens=100
                )
            )
            action = (response.choices[0].message.content or "").strip()
            logger.info(f"   Decision: {action}")
            return action
        except Exception as e:
            logger.error(f"LLM Error: {str(e)}")
            return "ACTION: navigate(http://localhost:8000/dashboard)"

    async def execute_action(self, action_str: str) -> bool:
        """Execute action"""
        try:
            logger.info(f"🎬 Executing: {action_str}")
            
            if self.registry.should_skip(action_str):
                logger.warning(f"⚠️  LOOP DETECTED: Skipping repeated failed action")
                self.registry.record(action_str, False)
                return False
            
            result = False
            if action_str.startswith("ACTION: navigate("):
                url = action_str.split("navigate(")[1].rstrip(")")
                result = await self.navigate(url)
            
            elif action_str.startswith("ACTION: fill_input("):
                content = action_str.split("(", 1)[1].rsplit(")", 1)[0]
                parts = [p.strip().strip('"\'') for p in content.split(",", 1)]
                if len(parts) == 2:
                    field_label, value = parts
                    result = await self._smart_fill(field_label, value)
            
            elif action_str.startswith("ACTION: click_button("):
                button = action_str.split("(")[1].rstrip(")")
                button = button.strip('"\'')
                result = await self._smart_click(button)
            
            elif action_str.startswith("ACTION: task_complete()"):
                if await self.check_task_completion():
                    self.task_complete = True
                    result = True
                    logger.info("✅ TASK MARKED COMPLETE (verified)")
            
            self.registry.record(action_str, result)
            
            await asyncio.sleep(self.step_delay)
            return result
            
        except Exception as e:
            logger.error(f"Error executing action: {str(e)}")
            self.registry.record(action_str, False)
            return False

    async def run(self):
        """Run the observation-driven agent"""
        try:
            logger.info("\n" + "=" * 80)
            logger.info("🚀 OBSERVATION-DRIVEN IT SUPPORT AGENT")
            logger.info("🧠 LLM: Groq API (Llama-3.3-70b-versatile)")
            logger.info("📋 EXECUTION MODE: Observe → Think → Act (Loop)")
            logger.info("=" * 80)
            logger.info(f"📝 TASK: {self.task}\n")
            
            await self.init_browser()
            await self.navigate(f"{BACKEND_URL}/")
            
            logger.info("=" * 80)
            logger.info("[PHASE: EXECUTION - Every step is observation-driven]")
            logger.info("=" * 80 + "\n")
            
            failed_actions = 0
            
            for step in range(self.max_steps):
                self.step_count = step + 1
                try:
                    logger.info(f"{'='*80}")
                    logger.info(f"⏱️  STEP {self.step_count}/{self.max_steps}")
                    logger.info("="*80)
                    
                    if await self.check_task_completion():
                        self.task_complete = True
                        logger.info("\n✅ TASK COMPLETE!\n")
                        break
                    
                    logger.info("\n👁️  OBSERVE: Reading page state and UI elements...")
                    page_state = await self.get_page_state()
                    logger.info(page_state)
                    
                    logger.info("\n🧠 THINK: Analyzing state and deciding next action...")
                    action = await self.decide_next_action(page_state)
                    logger.info(f"   Decision: {action}\n")
                    
                    logger.info("🎬 ACT: Executing action...")
                    success = await self.execute_action(action)
                    
                    if success:
                        failed_actions = 0
                        logger.info(f"   ✓ Success({self.step_count})")
                    else:
                        failed_actions += 1
                        logger.info(f"   ✗ Failed({failed_actions})")
                    
                    if success:
                        if await self.check_task_completion():
                            self.task_complete = True
                            logger.info("\n✅ TASK COMPLETE!\n")
                            break
                    
                    if failed_actions >= 3:
                        logger.warning(f"⚠️  {failed_actions} failures - attempting recovery")
                        await self.navigate(f"{BACKEND_URL}/")
                        failed_actions = 0
                    
                    logger.info("")
                    
                except Exception as step_error:
                    logger.error(f"Error in step: {str(step_error)}")
                    failed_actions += 1
                    if failed_actions >= 5:
                        break
            
            logger.info("\n" + "=" * 80)
            if self.step_count >= self.max_steps:
                logger.warning(f"⚠️  Max steps ({self.max_steps}) reached")
            
            result = "✅ SUCCESS" if self.task_complete else "⚠️  INCOMPLETE"
            logger.info(f"FINAL RESULT: {result} (in {self.step_count} steps)")
            logger.info("=" * 80 + "\n")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Agent fatal error: {str(e)}", exc_info=True)
            return "❌ FAILED"
        finally:
            try:
                await self.close_browser()
            except Exception as e:
                logger.warning(f"Error during browser cleanup: {str(e)}")


async def main():
    """Main function with CLI input support"""
    print("\n" + "=" * 80)
    print("🤖 IT SUPPORT AGENT - OBSERVATION-DRIVEN AUTOMATION")
    print("=" * 80)
    print("\nEnter your IT admin request:")
    print("Examples:")
    print("  'Create a new user with email demo@example.com'")
    print("  'Reset password for admin'")
    print("  'Login and show all users'")
    print("\nOr press Enter for default: Create user 'testuser@example.com'\n")
    
    user_input = input("📝 Enter task: ").strip()
    
    if not user_input:
        user_input = "Create user testuser@example.com"
        logger.info(f"Using default task: {user_input}")
    
    # Create and run agent
    agent = ITSupportAgent(task=user_input)
    result = await agent.run()
    
    return result


if __name__ == "__main__":
    asyncio.run(main())
"""
OBSERVATION-DRIVEN IT SUPPORT AGENT - Adaptive UI Automation

Key Features:
1. Observation-driven decision making: observe → think → act
2. No pre-planning: adapts to actual UI structure dynamically
3. Prevents hallucinations: LLM only suggests visible buttons/fields
4. Tracks action history to detect and prevent loops
5. Human-like behavior: reads screen before taking action
6. Adaptive recovery: navigates back on repeated failures
"""

import asyncio
import logging
import os
from pathlib import Path
from typing import Optional, List, Set, Dict
import re
from playwright.async_api import async_playwright, Browser, Page
from groq import Groq
from dotenv import load_dotenv

# Load environment variables from .env file
env_path = Path(__file__).parent / '.env'
load_dotenv(env_path)

# Configure Groq API
GROQ_API_KEY = os.getenv('GROQ_API_KEY')
if not GROQ_API_KEY:
    raise ValueError("❌ GROQ_API_KEY not found in .env file. Please add it.")

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# System prompt for the IT Support Agent
SYSTEM_PROMPT = """You are an AI IT Support Agent.

Your goal is to complete IT admin tasks by using a web browser like a human.

Admin Panel URL: http://localhost:8000

You must:

* Open the website
* Login
* Navigate pages
* Click buttons
* Fill forms
* Complete the task step-by-step

Do not:

* Use APIs
* Skip steps
* Assume anything

Always act like a human using the browser."""

# Observation-driven decision prompt
DECISION_PROMPT = """You are an INTELLIGENT browser automation agent that completes tasks by observing and acting.

🧠 CRITICAL THINKING RULES:
1. CAREFULLY examine the PAGE STATE - it includes CLICKABLE ELEMENTS (buttons, links, divs)
2. CLICKABLE ELEMENTS show type: button, link, or clickable
3. If you don't see a clickable element in the list, look in the PAGE CONTENT text
4. If a field already has a value, DO NOT refill it - move to the next step
5. Look for the NEXT logical step in the task
6. ONLY interact with VISIBLE elements shown in the AGENT OBSERVES section
7. After filling a field, click the next button/link to progress
8. When you see the task goal achieved, declare: ACTION: task_complete()
9. If stuck, try DIRECT URL NAVIGATION instead of searching for buttons
10. Return ONLY one ACTION command - no explanation

🎯 AVAILABLE ACTIONS - USE EXACT FORMAT:
- ACTION: navigate(http://localhost:8000/users)  - Go directly to URL
- ACTION: fill_input("Email Address:", "admin@example.com")  - Fill input (use quotes around field label AND value!)
- ACTION: click_button("Sign In")  - Click button text shown in CLICKABLE ELEMENTS
- ACTION: press_key(Enter)  - Press Enter key
- ACTION: task_complete()  - When goal achieved

📋 SMART AGENT BEHAVIOR:
- Read page state COMPLETELY before deciding
- Links are shown as: "link: text here" - click those just like buttons!
- Buttons are shown as: "button: text here"
- If element list is empty but page shows content, the elements might not be detected - try clicking based on page content
- DIRECT NAVIGATION: If stuck trying to click, navigate directly to /users, /dashboard, or /logout
- Use page URL as context: if you're at /dashboard, navigate directly to /users

⚠️  ACTION FORMAT EXAMPLES:
✓ CORRECT: ACTION: fill_input("Email Address:", "admin@example.com")
✗ DO NOT USE: ACTION: fill_input(label="Email Address:", value="admin@example.com")
✓ CORRECT: ACTION: click_button("🔄 Reset Password")
✓ CORRECT: ACTION: navigate(http://localhost:8000/users)


REMEMBER: Links shown in CLICKABLE ELEMENTS are just as usable as buttons - don't ignore links!"""


class ActionRegistry:
    """Prevents repeated actions and detects loops"""
    def __init__(self, max_repetitions: int = 2):
        # store history as list of dicts: {"action": str, "success": Optional[bool]}
        self.history: List[Dict[str, str | bool | None]] = []
        self.max_repetitions = max_repetitions

    def record(self, action: str, success: Optional[bool] = None) -> None:
        """Record an executed action with optional success flag"""
        self.history.append({"action": action, "success": success})

    def should_skip(self, action: str) -> bool:
        """Check if we've already tried this action recently and it failed repeatedly"""
        recent = self.history[-6:]
        names = [str(h.get("action", "")) for h in recent]
        repetition_count = sum(1 for a in names if a == action)
        # count explicit failures for this action in recent history
        failure_count = sum(1 for h in recent if str(h.get("action", "")) == action and h.get("success") is False)
        # skip if we've seen repeated explicit failures, or too many repetitions
        return failure_count >= self.max_repetitions or repetition_count >= (self.max_repetitions * 2)

    def detect_loop(self) -> bool:
        """Detect if we're in a loop (same 2-3 actions repeating)"""
        if len(self.history) < 6:
            return False

        recent = [str(h.get("action", "")) for h in self.history[-6:]]
        pattern = recent[:3]
        return recent[3:] == pattern

    def get_last_action(self) -> Optional[str]:
        """Get the last executed action name"""
        return str(self.history[-1].get("action", "")) if self.history else None


class AgentState:
    """Tracks agent progress to prevent redundant actions"""
    def __init__(self):
        self.current_url = "about:blank"
        self.filled_fields: Dict[str, str] = {}
        self.clicked_buttons: Set[str] = set()
        self.page_history: List[str] = []
        
    def update_url(self, url: str) -> None:
        """Track URL changes"""
        if url != self.current_url:
            self.page_history.append(url)
            self.current_url = url
    
    def record_fill(self, field: str, value: str) -> None:
        """Track filled fields"""
        self.filled_fields[field] = value
    
    def record_click(self, button: str) -> None:
        """Track clicked buttons"""
        self.clicked_buttons.add(button)
    
    def was_filled(self, field: str) -> bool:
        """Check if field was already filled"""
        return field in self.filled_fields
    
    def was_clicked(self, button: str) -> bool:
        """Check if button was already clicked"""
        return button in self.clicked_buttons


class ITSupportAgent:
    """Observation-driven IT Support Agent with adaptive UI interaction"""
    
    def __init__(self, task: str, step_delay: float = 2.0):
        self.client = Groq(api_key=GROQ_API_KEY)
        self.browser: Optional[Browser] = None
        self.page: Optional[Page] = None
        self.task = task  # Keep the task description for context
        self.task_complete = False
        self.max_steps = 50  # Increased from 30 to allow full completion
        self.step_count = 0
        self._last_action_source: Optional[str] = None
        self.step_delay = step_delay
        self.registry = ActionRegistry(max_repetitions=3)
        self.state = AgentState()
        
        # Detect task type dynamically
        self.task_type = self._detect_task_type(task)
        
        # Extract relevant parameters based on task type
        if self.task_type == "create_user":
            self.target_email = self._extract_target_email(task)
        elif self.task_type == "reset_password":
            self.target_username = self._extract_username(task)
        else:
            self.target_email = None
            self.target_username = None
        
        logger.info(f"✅ Initialized Observation-Driven Agent (Task Type: {self.task_type})")
    
    def _detect_task_type(self, task: str) -> str:
        """Detect the type of task from the description"""
        task_lower = task.lower()
        
        # Check for different task types in priority order
        if "create" in task_lower and "user" in task_lower:
            return "create_user"
        elif "reset" in task_lower and "password" in task_lower:
            return "reset_password"
        elif "show" in task_lower and "user" in task_lower:
            return "show_users"
        elif "list" in task_lower and "user" in task_lower:
            return "show_users"
        elif "logout" in task_lower or "log out" in task_lower:
            return "logout"
        elif "login" in task_lower:
            return "login"
        else:
            # Default to create_user if unclear
            logger.warning(f"⚠️  Task type unclear. Defaulting to 'create_user'")
            return "create_user"
    
    def _extract_target_email(self, task: str) -> str:
        """Extract the target email from the task description using regex"""
        # Pattern to match emails: word@domain.format
        email_pattern = r'([a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,})'
        matches = re.findall(email_pattern, task)
        
        if matches:
            # Return the first email found (most likely the target)
            return matches[0]
        else:
            # Fallback if no email found
            logger.warning("⚠️  No email found in task. Using placeholder.")
            return "user@example.com"
    
    def _extract_username(self, task: str) -> str:
        """Extract the username from the task description"""
        task_lower = task.lower()
        
        # Common patterns: "for admin", "user admin", etc.
        patterns = [
            r"for\s+(\w+)",
            r"user\s+(\w+)",
            r"username\s+(\w+)",
            r"(\w+)\s+account",
        ]
        
        for pattern in patterns:
            match = re.search(pattern, task_lower)
            if match:
                username = match.group(1)
                # Filter out common non-username words
                if username not in ["the", "a", "an", "user", "admin", "account"]:
                    return username
        
        # Defaults
        if "admin" in task_lower:
            return "admin"
        return "user"
        
    async def init_browser(self):
        """Initialize the browser"""
        logger.info("Initializing browser...")
        playwright = await async_playwright().start()
        self.browser = await playwright.chromium.launch(headless=False)
        self.page = await self.browser.new_page()
        logger.info("✅ Browser initialized")

    async def close_browser(self):
        """Close browser"""
        if self.browser:
            await self.browser.close()
            logger.info("🔌 Browser closed")

    async def get_page_state(self) -> str:
        """Get current page state - detect ALL clickable elements, not just buttons"""
        try:
            assert self.page is not None
            current_url = self.page.url
            visible_text = await self.page.evaluate("() => document.body.innerText")
            
            # Get ALL clickable elements: buttons, links, divs with click handlers, etc.
            clickables = await self.page.evaluate("""() => {
                const elements = [];
                
                // Get buttons
                try {
                    Array.from(document.querySelectorAll('button')).forEach(el => {
                        if (el.offsetParent !== null && el.innerText && el.innerText.trim()) {
                            elements.push({type: 'button', text: el.innerText.trim()});
                        }
                    });
                } catch(e) {}
                
                // Get links (a tags) - be very comprehensive
                try {
                    Array.from(document.querySelectorAll('a')).forEach(el => {
                        if (el.offsetParent !== null) {
                            const text = el.innerText?.trim() || el.textContent?.trim() || el.getAttribute('aria-label')?.trim() || '';
                            if (text && text.length > 0) {
                                elements.push({type: 'link', text: text});
                            }
                        }
                    });
                } catch(e) {}
                
                // Get divs/elements with onclick or role=button
                try {
                    Array.from(document.querySelectorAll('[onclick], [role="button"]')).forEach(el => {
                        if (el.offsetParent !== null && el.innerText && el.innerText.trim()) {
                            elements.push({type: 'clickable', text: el.innerText.trim()});
                        }
                    });
                } catch(e) {}
                
                // Remove duplicates and empty
                const seen = new Set();
                return elements.filter(e => e.text && e.text.length > 1 && !seen.has(e.text.toLowerCase()) && seen.add(e.text.toLowerCase()) && true);
            }""")
            
            # Get VISIBLE input fields only
            inputs = await self.page.evaluate("""() => {
                return Array.from(document.querySelectorAll('input')).filter(inp => {
                    const style = window.getComputedStyle(inp);
                    const isVisible = style.display !== 'none' && style.visibility !== 'hidden' && inp.offsetParent !== null;
                    const isHidden = inp.type === 'hidden';
                    return isVisible && !isHidden;
                }).map(inp => {
                    // Find the associated label
                    let labelText = '';
                    if (inp.id) {
                        const label = document.querySelector(`label[for="${inp.id}"]`);
                        if (label) labelText = label.innerText?.trim() || '';
                    }
                    if (!labelText) {
                        // Try to find label by looking for nearest label ancestor
                        const parentLabel = inp.closest('label');
                        if (parentLabel) labelText = parentLabel.innerText?.trim() || '';
                    }
                    
                    return {
                        placeholder: inp.placeholder || inp.name || inp.id || 'unknown',
                        type: inp.type,
                        value: inp.value,
                        name: inp.name,
                        id: inp.id,
                        label: labelText
                    }
                })
            }""")
            
            # Build input field description
            input_descriptions = []
            for inp in inputs:
                field_id = f" [id: {inp['id']}]" if inp['id'] else ""
                field_label = f" ({inp['label']})" if inp['label'] else ""
                placeholder = inp['placeholder'] or inp['name'] or 'unknown'
                input_descriptions.append(f"  • {placeholder}{field_label}{field_id} = '{inp['value']}'")
            
            page_info = f"""
👁️  AGENT OBSERVES:
URL: {current_url}

🖱️ CLICKABLE ELEMENTS:
{chr(10).join([f'  • {c["type"]}: "{c["text"]}"' for c in clickables[:15]]) if clickables else '  (none)'}

📝 INPUT FIELDS:
{chr(10).join(input_descriptions) if input_descriptions else '  (none)'}

📄 PAGE CONTENT (first 800 chars):
{visible_text[:800]}"""
            
            return page_info
        except Exception as e:
            logger.error(f"Error in get_page_state: {str(e)}")
            return "Error reading page state"

    async def check_task_completion(self) -> bool:
        """Check if the task has been completed based on task type"""
        try:
            assert self.page is not None
            page_text = await self.page.evaluate("() => document.body.innerText")
            current_url = self.page.url
            
            # Task-specific verification logic
            if self.task_type == "create_user":
                # Verify user was created and is visible in the list
                has_user = self.target_email in page_text
                has_list = "List Users" in page_text or "User Management" in page_text
                if has_user and has_list:
                    logger.info(f"✅ SUCCESS VERIFICATION: User '{self.target_email}' successfully created and VISIBLE in user list!")
                    return True
                return False
            
            elif self.task_type == "reset_password":
                # For reset password, MUST verify actual completion
                # 1. Must be on the /users (User Management) page
                # 2. Must see a success message confirming the reset
                is_on_users_page = "/users" in current_url
                
                # Look for clear success message - not just generic "password" or "reset" text
                success_patterns = [
                    r"password\s+successfully\s+reset",
                    r"successfully\s+reset.*newpassword",
                    r"reset.*successful",
                    r"password.*changed",
                    r"temporary.*password.*newpassword",
                ]
                
                has_clear_success = any(
                    re.search(pattern, page_text.lower()) 
                    for pattern in success_patterns
                )
                
                if is_on_users_page:
                    if has_clear_success:
                        logger.info(f"✅ SUCCESS VERIFICATION: Password successfully reset! Found success message in page.")
                        return True
                    
                    # ADDITIONAL CHECK: Direct search for the exact success message text
                    if "Password successfully reset to:" in page_text or "password successfully reset" in page_text.lower():
                        logger.info(f"✅ SUCCESS VERIFICATION: Password reset confirmation found!")
                        return True
                    
                    # Check if user exists in the list
                    if "No users created yet" in page_text:
                        logger.warning(f"⚠️  No users in system - cannot reset password for non-existent user")
                        logger.info(f"💡 SOLUTION: User needs to be created first. Please create 'admin@example.com' user before resetting password")
                        return False
                    
                    logger.debug(f"Page text length: {len(page_text)}")
                    if len(page_text) < 500:
                        logger.debug(f"⚠️  Page content seems minimal (only {len(page_text)} chars)")
                        logger.debug(f"First 200 chars: {page_text[:200]}")
                
                # Don't accept other pages as completion
                if not is_on_users_page:
                    logger.info(f"⏳ Not yet on User Management page - task not complete yet")
                else:
                    logger.info(f"⏳ On User Management page but no success message detected yet")
                return False
            
            elif self.task_type == "logout":
                # Verify we're back at the login page
                if "/login" in current_url or ("Admin Panel" in page_text and "Login" in page_text):
                    logger.info("✅ SUCCESS VERIFICATION: Successfully logged out!")
                    return True
                return False
            
            elif self.task_type == "show_users":
                # Verify we're on the user management page
                if "List Users" in page_text or ("User Management" in page_text and "Create User" in page_text):
                    logger.info("✅ SUCCESS VERIFICATION: User list displayed!")
                    return True
                return False
            
            else:
                # Unknown task type, default to checking URL
                logger.warning("⚠️  Unknown task type for completion check")
                return False
                
        except Exception as e:
            logger.error(f"Error verifying task completion: {str(e)}")
            return False
    
    async def verify_action_success(self, action_type: str, expected_change: dict) -> bool:
        """Verify that an action actually succeeded by checking page state change
        
        Args:
            action_type: Type of action ('fill', 'click', 'navigate')
            expected_change: Dict with what should change (e.g., {'url_contains': 'dashboard'})
        
        Returns:
            True if action verified as successful
        """
        try:
            assert self.page is not None
            await asyncio.sleep(0.5)  # Wait for page to update
            
            current_url = self.page.url
            page_text = await self.page.evaluate("() => document.body.innerText")
            
            # Verify URL change if expected
            if 'url_contains' in expected_change:
                if expected_change['url_contains'] in current_url:
                    logger.info(f"✓ Verified: URL changed to contain '{expected_change['url_contains']}'")
                    return True
                else:
                    logger.warning(f"✗ Verification failed: URL doesn't contain '{expected_change['url_contains']}'")
                    return False
            
            # Verify text appearance if expected
            if 'text_appears' in expected_change:
                if expected_change['text_appears'] in page_text:
                    logger.info(f"✓ Verified: Page now shows '{expected_change['text_appears']}'")
                    return True
                else:
                    logger.warning(f"✗ Verification failed: Text '{expected_change['text_appears']}' not found on page")
                    return False
            
            # Default: just check page is still responsive
            return True
        except Exception as e:
            logger.warning(f"Verification check failed: {str(e)}")
            return False

    async def click_button(self, button_text: str) -> bool:
        """Click a button by visible text - with form submission handling"""
        try:
            assert self.page is not None
            button = self.page.locator(f"button:has-text('{button_text}')")
            if await button.count() == 0:
                logger.warning(f"Button '{button_text}' not found")
                return False
            
            # Check if this is a form submission button
            is_form_submit = button_text.lower() in ["sign in", "submit", "login", "create user", "reset password"]
            
            if is_form_submit:
                # Wait for navigation if this is a form button
                try:
                    await self.page.wait_for_load_state("networkidle", timeout=8000)
                except:
                    pass
                
                await button.first.click()
                
                # Wait for page to load after submission
                try:
                    await self.page.wait_for_load_state("networkidle", timeout=8000)
                except:
                    pass
                    
                await asyncio.sleep(1.0)  # Extra wait for form processing
            else:
                await button.first.click()
                await asyncio.sleep(0.5)
            
            self.state.record_click(button_text)
            logger.info(f"✓ Clicked: {button_text}")
            return True
        except Exception as e:
            logger.warning(f"Could not click button: {str(e)}")
            return False

    async def fill_input(self, label: str, value: str) -> bool:
        """Fill an input field - with robust error handling"""
        try:
            if self.page is None or not self.page.context:
                logger.warning("Page is not available")
                return False
                
            label = label.strip().strip('"\'')
            value = value.strip().strip('"\'')
            
            logger.debug(f"Attempting to fill '{label}' with '{value}'")
            
            # Try by ID first (most reliable)
            if "username" in label.lower():
                field = self.page.locator("#username")
                if await field.count() > 0 and await field.is_visible():
                    await field.clear()
                    await field.fill(value)
                    await asyncio.sleep(0.3)
                    self.state.record_fill("username", value)
                    logger.info(f"✓ Filled username: {value}")
                    return True
            
            if "password" in label.lower():
                field = self.page.locator("#password")
                if await field.count() > 0 and await field.is_visible():
                    await field.clear()
                    await field.fill(value)
                    await asyncio.sleep(0.3)
                    self.state.record_fill("password", value)
                    logger.info(f"✓ Filled password field")
                    return True
            
            if "email" in label.lower():
                # Try reset_email first
                field = self.page.locator("#reset_email")
                if await field.count() > 0 and await field.is_visible():
                    await field.clear()
                    await field.fill(value)
                    await asyncio.sleep(0.3)
                    logger.info(f"✓ Filled email: {value}")
                    return True
                # Then try regular email field
                field = self.page.locator("input[type='email']:visible, input[name*='email']:visible")
                if await field.count() > 0:
                    await field.first.clear()
                    await field.first.fill(value)
                    await asyncio.sleep(0.3)
                    logger.info(f"✓ Filled email: {value}")
                    return True
            
            # Generic fallback
            field = self.page.locator(f"input[placeholder*='{label}']")
            if await field.count() > 0:
                await field.first.clear()
                await field.first.fill(value)
                await asyncio.sleep(0.3)
                self.state.record_fill(label, value)
                logger.info(f"✓ Filled field")
                return True
            
            logger.warning(f"Could not find field for: {label}")
            return False
        except Exception as e:
            logger.warning(f"Error filling field: {str(e)}")
            return False

    async def navigate(self, url: str) -> bool:
        """Navigate to a URL"""
        try:
            assert self.page is not None
            await self.page.goto(url, wait_until="networkidle", timeout=10000)
            await asyncio.sleep(0.5)
            self.state.update_url(self.page.url)
            logger.info(f"✓ Navigated to: {self.page.url}")
            return True
        except Exception as e:
            logger.warning(f"Could not navigate: {str(e)}")
            return False

    async def press_key(self, key: str) -> bool:
        """Press a keyboard key"""
        try:
            assert self.page is not None
            await self.page.keyboard.press(key)
            await asyncio.sleep(0.3)
            logger.info(f"✓ Pressed: {key}")
            return True
        except Exception as e:
            logger.warning(f"Could not press key: {str(e)}")
            return False

    async def decide_next_action(self, page_state: str) -> str:
        """Observation-driven decision with action memory to prevent loops"""
        logger.info("🧠 Analyzing observation... Deciding next action...")
        
        # Build detailed action history for LLM context
        recent_actions = []
        if self.registry.history:
            # Get last 10 actions for rich context
            for entry in self.registry.history[-10:]:
                action = str(entry.get("action", ""))
                success = entry.get("success")
                
                # Format action for readability
                if "navigate" in action:
                    url = action.split("navigate(")[1].rstrip(")") if "navigate(" in action else "?"
                    recent_actions.append(f"{'✓' if success else '✗'} Navigated to {url}")
                elif "fill_input" in action:
                    try:
                        parts = action.split("fill_input(")[1].rstrip(")").split(", ", 1)
                        field = parts[0] if len(parts) > 0 else "?"
                        recent_actions.append(f"{'✓' if success else '✗'} Filled field: {field}")
                    except:
                        recent_actions.append(f"{'✓' if success else '✗'} Filled input")
                elif "click_button" in action:
                    button = action.split("click_button(")[1].rstrip(")") if "click_button(" in action else "?"
                    recent_actions.append(f"{'✓' if success else '✗'} Clicked button: {button}")
        
        return await self._ask_groq(page_state, recent_actions)
    
    def _format_action_history(self, recent_actions: List[str]) -> str:
        """Format action history for LLM prompt"""
        if not recent_actions:
            return "ACTION HISTORY: This is the first action"
        
        return "RECENT ACTIONS (to avoid repeating):\n" + "\n".join([f"  {a}" for a in recent_actions[-5:]])

    async def _ask_groq(self, page_state: str, recent_actions: Optional[List[str]] = None) -> str:
        """Ask Groq for next action with intelligent stuck-detection and recovery"""
        
        # Advanced stuck detection - check for specific patterns
        stuck_pattern = None
        if recent_actions and len(recent_actions) >= 4:
            # Check if trying to click same element repeatedly
            last_4_clicks = [a for a in recent_actions[-4:] if "Clicked" in a]
            if len(last_4_clicks) >= 3:
                # Same click repeated multiple times
                if len(set(last_4_clicks)) == 1:
                    stuck_pattern = "STUCK_CLICK_LOOP"
            
            # Check if filling same field repeatedly
            last_4_fills = [a for a in recent_actions[-4:] if "Filled field" in a]
            if len(last_4_fills) >= 3:
                if len(set(last_4_fills)) == 1:
                    stuck_pattern = "STUCK_FILL_LOOP"
        
        # Format history context
        action_history = ""
        if recent_actions:
            action_history = self._format_action_history(recent_actions)
            action_history += "\n\n⚠️  CONTEXT: Avoid repeating these actions. If stuck, try a different approach."
        
        # Generate task-specific rules based on task type
        task_rules = self._generate_task_specific_rules()
        
        # Build recovery guidance based on stuck pattern
        recovery_guidance = ""
        if stuck_pattern == "STUCK_CLICK_LOOP":
            recovery_guidance = """
🆘 STUCK DETECTION: You're trying to click the same element repeatedly without success.

RECOVERY STRATEGY - Try these in order:
1. **First:** Look at the CLICKABLE ELEMENTS list again - is the element really there?
2. **Second:** Try a DIFFERENT ELEMENT if there are options (maybe you're clicking the wrong thing)
3. **THIRD (MOST EFFECTIVE):** Use DIRECT URL NAVIGATION instead!
   - If trying to go to User Management: ACTION: navigate(http://localhost:8000/users)
   - If trying to go to Dashboard: ACTION: navigate(http://localhost:8000/dashboard)
   - If trying to Logout: ACTION: navigate(http://localhost:8000/logout)
4. The element might not be detected properly - don't waste more steps trying to click it

🎯 BOTTOM LINE: If a click action fails repeatedly, STOP trying to click and NAVIGATE DIRECTLY to the URL"""
        elif stuck_pattern == "STUCK_FILL_LOOP":
            recovery_guidance = """
🆘 STUCK DETECTION: You're trying to fill the same field repeatedly.

RECOVERY STRATEGY:
1. Check INPUT FIELDS section - is the field already filled? If yes, don't fill again
2. Verify the value you're trying to enter is being passed correctly
3. If field truly won't fill, try CLICKING A BUTTON to submit what's already there
4. If that doesn't work, try NAVIGATING directly to bypass the form"""
        
        # Enhanced prompt with task-specific instructions
        enhanced_prompt = f"""{DECISION_PROMPT}

TASK: {self.task}
TASK TYPE: {self.task_type.upper().replace('_', ' ')}

{action_history}

{page_state}

{task_rules}

{recovery_guidance if recovery_guidance else ''}

💡 DECISION MAKING:
- If you see "link:" in CLICKABLE ELEMENTS, those are navigation links you can click
- Elements labeled "button:" are form buttons
- Elements labeled "clickable:" are divs or other elements with onclick handlers
- Click any of them using their shown text
- Don't assume non-existent buttons - use what you actually see

What is the NEXT SINGLE ACTION? (respond ONLY with ACTION: ...)"""
        
        try:
            loop = asyncio.get_event_loop()
            response = await loop.run_in_executor(
                None,
                lambda: self.client.chat.completions.create(
                    model="llama-3.3-70b-versatile",
                    messages=[{"role": "user", "content": enhanced_prompt}],
                    temperature=0.4,
                    max_tokens=100
                )
            )
            action = (response.choices[0].message.content or "").strip()
            logger.info(f"   Decision: {action}")
            return action
        except Exception as e:
            logger.error(f"LLM Error: {str(e)}")
            # Fallback to dashboard navigation
            return "ACTION: navigate(http://localhost:8000/dashboard)"
    
    def _generate_task_specific_rules(self) -> str:
        """Generate task-specific rules for the LLM based on task type"""
        
        if self.task_type == "create_user":
            return f"""===== TASK: CREATE NEW USER =====
1. After login, navigate to User Management page
2. In the "Create User" section, fill email field with: {self.target_email}
3. Click "Create User" button to submit
4. VERIFY success: user should appear in "List Users" section
5. ONLY declare task_complete() when {self.target_email} is visible in the list"""
        
        elif self.task_type == "reset_password":
            username = (self.target_username or "USER").upper()
            return f"""===== TASK: RESET PASSWORD FOR {username} =====
🚨 CRITICAL - READ AND FOLLOW EXACTLY:

THE PAGE HAS TWO SEPARATE FORMS:
1. "Create New User" form with "➕ Create User" button
2. "Reset Password" form with "🔄 Reset Password" button

⚠️  IMPORTANT: User must exist before you can reset password!
If no users are shown in the "User List" section, you MUST create one first.

WORKFLOW:
STEP 1: Check the User List section
- If it says "No users created yet", you MUST create a user first
- Create user email: admin@example.com
- Then proceed to STEP 2

STEP 2: Reset the password (only if user exists)
1. Confirm you are on /users page (User Management)
2. Locate the "Reset Password" section with heading "🔑 Reset Password"
3. Find the email input field in ONLY the Reset Password section
   - This field should have label "Email Address:" in the Reset Password section
   - Use field id="reset_email" if available
   - DO NOT use the field from Create New User section (id="email")
4. Fill this field with: admin@example.com
5. Look directly below that field for "🔄 Reset Password" button
6. Click ONLY this "🔄 Reset Password" button - do NOT click "➕ Create User"
7. Wait for page reload and look for green success message
8. When you see: "Password successfully reset" message - THEN declare task_complete()

CRITICAL REMINDERS:
- If "No users created yet" is shown, CREATE the user first!
- Fill email field ONCE - do not refill repeatedly
- Click the RESET PASSWORD button ONCE - do not click the Create User button
- Look for the success message after clicking
- Do not stay in refill loop - if fields empty after click, form submitted successfully
- If form fields like reset_email become EMPTY, that means the form was submitted to backend
- Once fields are empty AFTER clicking button = success, do not refill them"""

        elif self.task_type == "logout":
            return f"""===== TASK: LOGOUT =====
1. Look for the "Logout" button on the current page
2. Click the "Logout" button
3. Verify you are redirected to the login page
4. Declare task_complete() when back at the login screen"""
        
        elif self.task_type == "show_users":
            return f"""===== TASK: SHOW/LIST USERS =====
1. After login, navigate to User Management page
2. Look for the "List Users" section on the page
3. Verify users are displayed
4. Declare task_complete() when user list is visible"""
        
        else:
            return f"""===== TASK: GENERAL TASK =====
1. Observe the current page state carefully
2. Identify available buttons and fields
3. Decide the most logical next step based on the task
4. Execute the action and verify success"""

    async def execute_action(self, action_str: str) -> bool:
        """Execute action with advanced element detection and fallback strategies"""
        try:
            # Extract action type for logging
            action_type = action_str.split(":")[1].strip().split("(")[0] if ":" in action_str else "unknown"
            logger.info(f"🎬 Executing: {action_str}")
            
            # Special handling for reset_password task: detect stuck loops
            if self.task_type == "reset_password":
                # Count recent click_button actions for "🔄 Reset Password"
                recent_resets = sum(1 for e in self.registry.history[-8:] if "🔄 Reset Password" in str(e.get("action", "")))
                if recent_resets >= 3:
                    logger.error(f"❌ STUCK LOOP DETECTED: Tried resetting password {recent_resets} times without success")
                    logger.error(f"This usually means the user doesn't exist in the system.")
                    logger.error(f"✋ STOPPING: Cannot reset password for non-existent user. Create the user first.")
                    self.task_complete = False
                    return False
            
            # Check for loops - skip if we've tried this repeatedly without success
            if self.registry.should_skip(action_str):
                logger.warning(f"⚠️  LOOP DETECTED: Skipping repeated failed action")
                self.registry.record(action_str, False)
                return False
            
            # Execute the action
            result = False
            if action_str.startswith("ACTION: navigate("):
                url = action_str.split("navigate(")[1].rstrip(")")
                result = await self._smart_navigate(url)
            
            elif action_str.startswith("ACTION: fill_input(") or action_str.startswith("ACTION: fill_field("):
                # Handle both forms - extract content between parentheses
                content = action_str.split("(", 1)[1].rsplit(")", 1)[0]
                
                # Handle keyword arguments: label_or_placeholder="..." or value="..."
                import re
                # First try to extract keyword arguments
                label_match = re.search(r'(?:label_or_placeholder|label)=(["\'])([^"\']*)\1', content)
                value_match = re.search(r'value=(["\'])([^"\']*)\1', content)
                
                if label_match and value_match:
                    # Keyword arguments style
                    field_label = label_match.group(2)
                    value = value_match.group(2)
                else:
                    # Positional arguments style - split by comma
                    parts = [p.strip().strip('"\'') for p in content.split(",", 1)]
                    if len(parts) == 2:
                        field_label = parts[0]
                        value = parts[1]
                    else:
                        logger.warning(f"Could not parse fill_input arguments: {content}")
                        return False
                
                result = await self._smart_fill(field_label, value)
            
            elif action_str.startswith("ACTION: click_button(") or action_str.startswith("ACTION: click_text("):
                # Extract button text - handle quotes properly
                button = action_str.split("(")[1].rstrip(")")
                button = button.strip('"\'')
                
                # For reset_password and create_user tasks, wait for page load after button click
                # since these are form submissions that redirect
                if self.task_type in ["reset_password", "create_user"]:
                    try:
                        # Wait for any page navigation or load
                        if self.page:
                            await self.page.wait_for_load_state("networkidle", timeout=5000)
                    except:
                        pass  # Might not navigate, that's okay
                
                result = await self._smart_click(button)
                
                # After clicking form submit buttons, wait for the page to fully load
                if self.task_type in ["reset_password", "create_user"] and result:
                    try:
                        logger.debug(f"Waiting for page to load after form submission...")
                        if self.page:
                            await self.page.wait_for_load_state("networkidle", timeout=8000)
                        # Extra wait for any success message to render
                        await asyncio.sleep(1.0)
                        logger.debug(f"Page loaded after form click")
                    except asyncio.TimeoutError:
                        logger.debug(f"Timeout waiting for page load (might have loaded before)")
                        await asyncio.sleep(1.0)  # Still wait a bit
                    except Exception as e:
                        logger.debug(f"Wait error (might be okay): {str(e)}")
            
            elif action_str.startswith("ACTION: press_key("):
                key = action_str.split("press_key(")[1].rstrip(")")
                result = await self.press_key(key)
            
            elif action_str.startswith("ACTION: task_complete()"):
                # FINAL VERIFICATION: Check if task is actually complete
                if await self.check_task_completion():
                    self.task_complete = True
                    result = True
                    logger.info("✅ TASK MARKED COMPLETE (verified)")
                else:
                    logger.warning("⚠️  Task complete called but verification failed - continuing")
                    result = False
            else:
                logger.warning(f"❓ Unknown action format: {action_str}")
                result = False
            
            # Record in registry for loop detection
            self.registry.record(action_str, result)
            
            # Detect loops
            if self.registry.detect_loop():
                logger.warning("⚠️  LOOP DETECTED! Similar pattern repeating - breaking cycle")
                return False
            
            # Human-like delay between actions
            await asyncio.sleep(self.step_delay)
            return result
            
        except Exception as e:
            logger.error(f"Error executing action: {str(e)}")
            self.registry.record(action_str, False)
            return False
    
    async def _smart_click(self, text: str) -> bool:
        """Smart button/link click - handles button, link, div, etc. with intelligent fallbacks"""
        try:
            assert self.page is not None
            text = text.strip()
            if not text:
                logger.warning("Empty text provided for click")
                return False
            
            logger.debug(f"Attempting to click element with text: '{text}'")
            
            # Try multiple strategies to find and click the element
            # Create a reference to self.page to avoid Optional type issues in lambdas
            page = self.page
            strategies = [
                # 1. Direct button click by text
                ("button text", lambda: page.click(f"button:has-text('{text}')")),
                # 2. Link click by text
                ("link text", lambda: page.click(f"a:has-text('{text}')")),
                # 3. Div or other element with role="button"
                ("[role='button']", lambda: page.click(f"[role='button']:has-text('{text}')")),
                # 4. Any element with onclick attribute
                ("[onclick]", lambda: page.click(f"*:is(button,a,div,[onclick]):has-text('{text}')")),
            ]
            
            for strategy_name, strategy_func in strategies:
                try:
                    logger.debug(f"  Trying strategy: {strategy_name}")
                    await strategy_func()
                    await asyncio.sleep(0.3)
                    logger.info(f"✓ Clicked: {text} (via {strategy_name})")
                    self.state.record_click(text)
                    return True
                except Exception as e:
                    logger.debug(f"    Strategy '{strategy_name}' failed: {str(e)}")
                    continue
            
            # 5. Fallback: Use JavaScript to find and click any matching element
            logger.debug("  Trying JavaScript fallback...")
            success = await self.page.evaluate(f"""
            async () => {{
                const text = `{text}`;
                const elements = Array.from(document.querySelectorAll('*')).filter(el => 
                    el.innerText && el.innerText.includes(text) &&
                    (el.tagName === 'BUTTON' || el.tagName === 'A' || 
                     el.getAttribute('role') === 'button' || 
                     el.getAttribute('onclick') || 
                     window.getComputedStyle(el).cursor === 'pointer')
                );
                
                if (elements.length > 0) {{
                    elements[0].click();
                    return true;
                }}
                return false;
            }}
            """)
            
            if success:
                await asyncio.sleep(0.3)
                logger.info(f"✓ Clicked: {text} (via JavaScript)")
                self.state.record_click(text)
                return True
            
            # 6. INTELLIGENT FALLBACK: If trying to click something related to navigation (like "User Management"),
            #    try navigating directly to the associated URL
            if "user management" in text.lower() or "go to user" in text.lower() or "👥" in text:
                logger.info(f"📌 Smart fallback: Attempting direct navigation to /users")
                try:
                    await self._smart_navigate("http://localhost:8000/users")
                    return True
                except Exception as nav_e:
                    logger.debug(f"  Direct navigation fallback failed: {str(nav_e)}")
            
            logger.warning(f"✗ Could not find clickable element with text: '{text}'")
            return False
            
        except Exception as e:
            logger.error(f"Error in _smart_click: {str(e)}")
            return False
    
    async def _smart_fill(self, label: str, value: str) -> bool:
        """Smart input field fill - handles placeholder, name, label, etc."""
        try:
            assert self.page is not None
            label = label.strip().strip('"\'')
            value = value.strip().strip('"\'')
            
            logger.debug(f"Attempting to fill field '{label}' with value: '{value}'")
            
            # ===== PRIORITY: For reset_password task, MUST use reset_email field ======
            if self.task_type == "reset_password" and "email" in label.lower():
                logger.debug(f"[RESET_PASSWORD MODE] Targeting reset_email field specifically...")
                element = await self.page.query_selector("#reset_email")
                if element and await element.is_visible():
                    await element.click()
                    await asyncio.sleep(0.1)
                    await element.fill(value)
                    await asyncio.sleep(0.2)
                    logger.info(f"✓ Filled: {label} = {value} (via #reset_email ID - RESET PASSWORD FORM)")
                    self.state.record_fill("reset_email", value)
                    return True
                else:
                    logger.warning(f"Reset password task but #reset_email not found or not visible!")
            
            strategies = [
                # 1. By exact placeholder
                ("placeholder", f"input[placeholder='{label}']"),
                # 2. By name attribute
                ("name", f"input[name='{label}']"),
                # 3. By id attribute
                ("id", f"input[id='{label}']"),
                # 4. By partial placeholder match
                ("partial placeholder", f"input[placeholder*='{label.split()[0] if label else ''}']"),
            ]
            
            for strategy_name, selector in strategies:
                try:
                    logger.debug(f"  Trying strategy: {strategy_name}")
                    element = await self.page.query_selector(selector)
                    if element and await element.is_visible():
                        await element.click()
                        await asyncio.sleep(0.1)
                        await element.fill(value)
                        await asyncio.sleep(0.2)
                        logger.info(f"✓ Filled: {label} = {value} (via {strategy_name})")
                        self.state.record_fill(label, value)
                        return True
                except Exception as e:
                    logger.debug(f"    Strategy '{strategy_name}' failed: {str(e)}")
                    continue
            
            # 5. JavaScript fallback - find by label text association
            logger.debug("  Trying label association via JavaScript...")
            success = await self.page.evaluate(f"""
            async () => {{
                const fieldLabel = `{label}`;
                const fieldValue = `{value}`;
                
                // Try to find by label text
                const labels = Array.from(document.querySelectorAll('label'));
                for (const lbl of labels) {{
                    if (lbl.innerText.includes(fieldLabel)) {{
                        const forId = lbl.getAttribute('for');
                        if (forId) {{
                            const input = document.getElementById(forId);
                            if (input && input.offsetParent !== null) {{
                                input.value = fieldValue;
                                input.dispatchEvent(new Event('input', {{ bubbles: true }}));
                                input.dispatchEvent(new Event('change', {{ bubbles: true }}));
                                return true;
                            }}
                        }}
                    }}
                }}
                
                // Try to find first visible input not already filled
                const inputs = Array.from(document.querySelectorAll('input'));
                for (const inp of inputs) {{
                    if (inp.offsetParent !== null && inp.type !== 'hidden' && 
                        (inp.placeholder.includes(fieldLabel) || inp.name.includes(fieldLabel) || inp.id.includes(fieldLabel))) {{
                        inp.value = fieldValue;
                        inp.dispatchEvent(new Event('input', {{ bubbles: true }}));
                        inp.dispatchEvent(new Event('change', {{ bubbles: true }}));
                        return true;
                    }}
                }}
                
                return false;
            }}
            """)
            
            if success:
                await asyncio.sleep(0.3)
                logger.info(f"✓ Filled: {label} = {value} (via JavaScript)")
                self.state.record_fill(label, value)
                return True
            
            logger.warning(f"✗ Could not fill field: '{label}'")
            return False
            
        except Exception as e:
            logger.error(f"Error in _smart_fill: {str(e)}")
            return False
    
    async def _smart_navigate(self, url: str) -> bool:
        """Navigate to URL"""
        try:
            assert self.page is not None
            # Remove quotes if present
            url = url.strip().strip('"\'')
            await self.page.goto(url, wait_until="networkidle", timeout=15000)
            await asyncio.sleep(0.5)
            self.state.update_url(self.page.url)
            logger.info(f"✓ Navigated to: {self.page.url}")
            return True
        except Exception as e:
            logger.error(f"Error navigating to {url}: {str(e)}")
            return False

    async def run(self):
        """Run the observation-driven agent with clean logging"""
        try:
            logger.info("\n" + "=" * 80)
            logger.info("🚀 OBSERVATION-DRIVEN IT SUPPORT AGENT")
            logger.info("🧠 LLM: Groq API (Llama-3.3-70b-versatile)")
            logger.info("📋 EXECUTION MODE: Observe → Think → Act (Loop)")
            logger.info("=" * 80)
            logger.info(f"📝 TASK: {self.task}\n")
            
            await self.init_browser()
            
            logger.info("=" * 80)
            logger.info("[PHASE: EXECUTION - Every step is observation-driven]")
            logger.info("=" * 80 + "\n")
            
            failed_actions = 0
            consecutive_skips = 0
            
            for step in range(self.max_steps):
                self.step_count = step + 1
                try:
                    logger.info(f"{'='*80}")
                    logger.info(f"⏱️  STEP {self.step_count}/{self.max_steps}")
                    logger.info("="*80)
                    
                    # Check if task is already complete
                    if await self.check_task_completion():
                        self.task_complete = True
                        logger.info("\n✅ TASK COMPLETE!\n")
                        break
                    
                    # OBSERVE: Get current page state
                    logger.info("\n👁️  OBSERVE: Reading page state and UI elements...")
                    page_state = await self.get_page_state()
                    logger.info(page_state)
                    
                    # Check if we're stuck trying to reset password for non-existent user
                    if self.task_type == "reset_password" and "No users created yet" in page_state:
                        failed_actions += 1
                        logger.error(f"❌ Cannot complete reset password task: No users exist in system")
                        logger.error(f"   The user needs to be created first before resetting password")
                        if failed_actions >= 2:
                            logger.error(f"❌ Task FAILED: User doesn't exist. Create the user before resetting password.")
                            break
                    
                    # THINK: Decide next action based on observation
                    logger.info("\n🧠 THINK: Analyzing state and deciding next action...")
                    action = await self.decide_next_action(page_state)
                    logger.info(f"   Decision: {action}\n")
                    
                    # ACT: Execute the decided action
                    logger.info("🎬 ACT: Executing action...")
                    success = await self.execute_action(action)
                    
                    # Track success/failure for recovery
                    if success:
                        failed_actions = 0
                        consecutive_skips = 0
                        logger.info(f"   ✓ Success({self.step_count})")
                    else:
                        failed_actions += 1
                        logger.info(f"   ✗ Failed({failed_actions})")
                    
                    # Check completion after successful action
                    if success:
                        if await self.check_task_completion():
                            self.task_complete = True
                            logger.info("\n✅ TASK COMPLETE!\n")
                            break
                    
                    # Recovery: if multiple failures, try navigating to dashboard
                    if failed_actions >= 3:
                        logger.warning(f"⚠️  {failed_actions} failures - attempting recovery by navigating to dashboard")
                        await self.navigate("http://localhost:8000/dashboard")
                        failed_actions = 0
                    
                    # Prevent infinite skips
                    if not success and "should_skip" in str(self.registry.history[-1:]):
                        consecutive_skips += 1
                        if consecutive_skips >= 2:
                            logger.warning("⚠️  Too many skips - breaking to prevent infinite loops")
                            break
                    
                    logger.info("")  # Blank line for readability
                    
                except Exception as step_error:
                    logger.error(f"Error in step: {str(step_error)}")
                    failed_actions += 1
                    if failed_actions >= 5:
                        logger.error("Too many step errors - aborting")
                        break
            
            # Final result
            logger.info("\n" + "=" * 80)
            if self.step_count >= self.max_steps:
                logger.warning(f"⚠️  Max steps ({self.max_steps}) reached without completing task")
            
            result = "✅ SUCCESS" if self.task_complete else "⚠️  INCOMPLETE"
            logger.info(f"FINAL RESULT: {result} (in {self.step_count} steps)")
            logger.info("=" * 80 + "\n")
            
            return result
            
        except Exception as e:
            logger.error(f"❌ Agent fatal error: {str(e)}", exc_info=True)
            return "❌ FAILED"
        finally:
            # Ensure browser is closed even if error occurs
            try:
                await self.close_browser()
            except Exception as e:
                logger.warning(f"Error during browser cleanup: {str(e)}")


async def main():
    """Main function with CLI input support"""
    # Dynamic task input for internship demo
    print("\n" + "=" * 80)
    print("🤖 IT SUPPORT AGENT - OBSERVATION-DRIVEN AUTOMATION")
    print("=" * 80)
    print("\nEnter your IT admin request:")
    print("Examples:")
    print("  'Create a new user with email demo@example.com'")
    print("  'Reset password for admin'")
    print("  'Login and show all users'")
    print("\nOr press Enter for default: Create user 'testuser@example.com'\n")
    
    user_input = input("📝 Enter task: ").strip()
    
    # Default task if user presses Enter without input
    if not user_input:
        task = "Go to http://localhost:8000, login with username 'admin', navigate to User Management, and create a new user with email 'testuser@example.com'"
    else:
        # Enhance input with context
        if "http://localhost:8000" not in user_input:
            task = f"Go to http://localhost:8000, login with username 'admin', then {user_input}"
        else:
            task = user_input
    
    agent = ITSupportAgent(task=task)
    result = await agent.run()
    print(f"\n{'='*80}\nFinal Result: {result}\n{'='*80}\n")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logger.info("\n⏸️  Agent interrupted by user")
    except Exception as e:
        logger.error(f"❌ Fatal error: {str(e)}")
    finally:
        logger.info("🔌 Cleanup complete")
