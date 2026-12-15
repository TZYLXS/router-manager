"""TP-Link dynaform login password obfuscation (securityEncode/orgAuthPwd).

Public lookup constants extracted from the router stock web JavaScript.
Contains no user password; only reproduces the on-device transform.
"""

AUTH_KEY = "RDpbLfCPsJZ7fiv"
AUTH_DICT = "yLwVl0zKqws7LgKPRQ84Mdt708T1qQ3Ha7xv3H7NyU84p21BriUWBU43odz3iP4rBL3cD02KZciXTysVXiV8ngg6vL48rPJyAUw0HurW20xqxv9aYb4M9wK1Ae0wlro510qXeU07kV57fQMc8L6aLgMLwygtc0F10a0Dg70TOoouyFhdysuRMO51yY5ZlOZZLEal1h0t9YQW0Ko7oBwmCAHoic4HYbUyVeU3sfQ1xtXcPcf1aT303wAQhv66qzW"

def encode_password(password: str) -> str:
    """Reproduce $.orgAuthPwd: XOR char codes, index into the dictionary.

    Each iteration resets both operands to 187; when one input is shorter,
    the missing side stays 187. Output length is max(len(key), len(password)).
    """
    a = AUTH_KEY
    b = password or ''
    c = AUTH_DICT
    ga, gb, k = len(a), len(b), len(c)
    out = []
    for p in range(max(ga, gb)):
        left = right = 187
        if p >= ga:
            right = ord(b[p])
        elif p >= gb:
            left = ord(a[p])
        else:
            left = ord(a[p])
            right = ord(b[p])
        out.append(c[(left ^ right) % k])
    return ''.join(out)
