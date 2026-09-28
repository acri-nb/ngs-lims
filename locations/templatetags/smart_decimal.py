from django import template

register = template.Library()

@register.filter(name='smart_temp')
def smart_temp(value):
    try:
        # Enforce maximum 2 decimal places first (e.g., 8.100 -> "8.10")
        formatted = f"{float(value):.2f}"
        
        # If it ends with '0', trim just that last zero (e.g., "8.10" -> "8.1", "8.00" -> "8.0")
        if formatted.endswith('0'):
            formatted = formatted[:-1]
            
        return formatted
    except (ValueError, TypeError):
        return value

@register.filter(name='smart_decimal')
def smart_decimal(value, arg="1,2"):
    """
    Formats a number with a flexible minimum and maximum number of decimal places.
    Syntax in template: {{ value|smart_decimal:"min,max" }}
    Default is "1,2" (min 1 decimal, max 2 decimals).
    """
    try:
        # Parse arguments (default to min=1, max=2 if parsing fails)
        try:
            min_dec, max_dec = map(int, arg.split(','))
        except (ValueError, AttributeError):
            min_dec, max_dec = 1, 2

        # 1. Enforce the absolute maximum precision first
        formatted = f"{float(value):.{max_dec}f}"
        
        # 2. Dynamically strip trailing zeros down to the minimum limit
        if '.' in formatted:
            int_part, dec_part = formatted.split('.')
            
            # Strip trailing zeros from the right of the decimal part
            dec_part = dec_part.rstrip('0')
            
            # Ensure the decimal part meets the minimum length requirement
            if len(dec_part) < min_dec:
                dec_part = dec_part.ljust(min_dec, '0')
                
            # Combine back together (drop dot completely if min_dec is 0 and no decimals remain)
            formatted = f"{int_part}.{dec_part}" if dec_part else int_part

        return formatted
        
    except (ValueError, TypeError):
        return value
