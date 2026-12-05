# Test different import patterns
try:
    from playwright_stealth import stealth
    print("stealth works")
except Exception as e:
    print(f"stealth failed: {e}")

try:
    from playwright_stealth import stealth_async
    print("stealth_async works")
except Exception as e:
    print(f"stealth_async failed: {e}")

try:
    import playwright_stealth
    print("module:", dir(playwright_stealth))
except Exception as e:
    print(f"module failed: {e}")
