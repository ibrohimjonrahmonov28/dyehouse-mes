from apps.core.models import Stage


def stages(request):
    """Barcha aktiv bo'limlarni hamma sahifaga uzatadi."""
    if not request.user.is_authenticated:
        return {"nav_stages": []}
    return {"nav_stages": Stage.objects.filter(is_active=True).order_by("name")}
