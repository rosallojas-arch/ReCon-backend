import json

from django.contrib.auth import authenticate, login, logout
from django.http import JsonResponse
from django.middleware.csrf import get_token
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods


def session_response(request):
    user = request.user
    staff = user.is_authenticated and user.is_active and user.is_staff
    return JsonResponse({
        "user": {"username": user.get_username()} if staff else None,
        "csrf_token": get_token(request),
    })


@never_cache
@csrf_protect
@require_http_methods(["GET", "POST", "DELETE"])
def staff_session(request):
    if request.method == "GET":
        return session_response(request)

    if request.method == "DELETE":
        logout(request)
        return session_response(request)

    try:
        data = json.loads(request.body)
    except (ValueError, UnicodeError):
        return JsonResponse({"detail": "Invalid JSON."}, status=400)

    if not isinstance(data, dict):
        return JsonResponse({"detail": "Invalid sign-in data."}, status=400)
    username = data.get("username")
    password = data.get("password")
    if not isinstance(username, str) or not isinstance(password, str):
        return JsonResponse({"detail": "Enter your username and password."}, status=400)

    user = authenticate(request, username=username, password=password)
    if user is None or not user.is_active or not user.is_staff:
        return JsonResponse({"detail": "The supplied credentials do not allow staff access."}, status=403)
    login(request, user)
    request.session.set_expiry(None if data.get("remember") is True else 0)
    return session_response(request)
