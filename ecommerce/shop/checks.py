from django.conf import settings
from django.core.checks import Warning, register, Tags

ENV_NAMES = {
    'legal_name': 'SHOP_LEGAL_NAME',
    'email': 'SHOP_EMAIL',
    'phone': 'SHOP_PHONE',
    'address': 'SHOP_ADDRESS',
    'jurisdiction': 'SHOP_JURISDICTION_CITY',
}


@register(Tags.compatibility, deploy=True)
def shop_details_check(app_configs, **kwargs):
    """Shown by "manage.py check --deploy": the policy pages need real business details."""
    missing = [ENV_NAMES[k] for k in settings.SHOP_REQUIRED_DETAILS if not settings.SHOP.get(k)]
    if not missing:
        return []
    return [Warning(
        "Business details for the Contact and policy pages are not set: " + ", ".join(missing),
        hint="Set them as environment variables (see .env.example). Until then the pages show "
             "highlighted placeholders, and Razorpay may not approve live payments.",
        id='shop.W001',
    )]
