from django.shortcuts import render, redirect, get_object_or_404
from shop.models import Categories, Product
from django.contrib.auth.models import User
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.contrib import messages
from django.utils.http import url_has_allowed_host_and_scheme


def category(request):
    items = Categories.objects.all()
    return render(request, 'category.html', {'items': items})


def product(request, i):
    item = get_object_or_404(Categories, id=i)
    product = Product.objects.filter(category=item, available=True)
    return render(request, "product.html", {"item": item, "product": product})


def productdetails(request, i):
    p = get_object_or_404(Product, id=i, available=True)
    return render(request, "productdetails.html", {'product': p})


def register(request):
    if request.user.is_authenticated:
        return redirect('shop:category')
    form = {}
    if request.method == "POST":
        form = {k: request.POST.get(k, '').strip() for k in ('u', 'fn', 'ln', 'em')}
        p = request.POST.get("p", "")
        cp = request.POST.get("cp", "")
        errors = []
        if not form['u'] or not p or not form['em']:
            errors.append("Username, email and password are required.")
        if form['u'] and User.objects.filter(username__iexact=form['u']).exists():
            errors.append("That username is already taken.")
        if form['em']:
            try:
                validate_email(form['em'])
            except ValidationError:
                errors.append("Enter a valid email address.")
        if p != cp:
            errors.append("Passwords do not match.")
        elif p:
            candidate = User(username=form['u'], first_name=form['fn'], last_name=form['ln'], email=form['em'])
            try:
                validate_password(p, candidate)
            except ValidationError as e:
                errors.extend(e.messages)
        if errors:
            for e in errors:
                messages.error(request, e)
        else:
            user = User.objects.create_user(username=form['u'], password=p, first_name=form['fn'],
                                            last_name=form['ln'], email=form['em'])
            login(request, user)
            messages.success(request, f"Welcome, {user.username}! Your account has been created.")
            return redirect('shop:category')
    return render(request, 'register.html', {'form': form})


def user_login(request):
    next_url = request.POST.get('next') or request.GET.get('next') or ''
    if not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()},
                                           require_https=request.is_secure()):
        next_url = ''
    if request.method == "POST":
        u = request.POST.get("u", "")
        p = request.POST.get("p", "")
        user = authenticate(request, username=u, password=p)
        if user:
            login(request, user)
            return redirect(next_url or 'shop:category')
        messages.error(request, "Invalid username or password.")
    return render(request, 'userlogin.html', {'next': next_url})


def user_logout(request):
    logout(request)
    return redirect('shop:category')
