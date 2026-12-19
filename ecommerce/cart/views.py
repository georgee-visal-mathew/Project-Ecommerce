import json
import logging
import re

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseBadRequest
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.db import transaction
from django.conf import settings
import razorpay

from shop.models import Product
from cart.models import Cart, Payment, Order
from cart.payments import razorpay_client, mark_order_paid

log = logging.getLogger(__name__)

# Stock is only taken when an order is paid for. Until then the cart just
# holds a wish, limited to what is currently in stock.


@login_required
def add_to_cart(request, i):
    p = get_object_or_404(Product, id=i, available=True)
    cart = Cart.objects.filter(user=request.user, product=p).first()
    in_cart = cart.quantity if cart else 0
    if in_cart >= p.stock:
        if p.stock > 0:
            messages.warning(request, f"Only {p.stock} of {p.name} in stock, and they're all in your cart.")
        else:
            messages.warning(request, f"{p.name} is out of stock.")
    elif cart:
        cart.quantity += 1
        cart.save()
    else:
        Cart.objects.create(product=p, user=request.user, quantity=1)
    return redirect('cart:cartview')


@login_required
def cartview(request):
    cart = Cart.objects.filter(user=request.user).select_related('product')
    total = sum(i.subtotal() for i in cart)
    return render(request, 'cart.html', {'cart': cart, 'total': total})


@login_required
def cart_minus(request, i):
    cart = Cart.objects.filter(user=request.user, product_id=i).first()
    if cart:
        if cart.quantity > 1:
            cart.quantity -= 1
            cart.save()
        else:
            cart.delete()
    return redirect('cart:cartview')


@login_required
def cart_trash(request, i):
    Cart.objects.filter(user=request.user, product_id=i).delete()
    return redirect('cart:cartview')


def _validate_address(data):
    errors = []
    if not re.fullmatch(r'[6-9]\d{9}', data['ph']):
        errors.append("Enter a valid 10-digit mobile number.")
    if not data['a']:
        errors.append("Enter your delivery address.")
    if not re.fullmatch(r'[1-9]\d{5}', data['pin']):
        errors.append("Enter a valid 6-digit pincode.")
    if len(data['lm']) > 30:
        errors.append("Landmark must be 30 characters or fewer.")
    return errors


@login_required
def place_order(request):
    u = request.user
    cart = list(Cart.objects.filter(user=u).select_related('product'))
    if not cart:
        messages.info(request, "Your cart is empty.")
        return redirect('cart:cartview')

    short = [i for i in cart if i.quantity > i.product.stock or not i.product.available]
    if short:
        for i in short:
            messages.warning(request, f"Only {max(i.product.stock, 0)} of {i.product.name} left. "
                                      f"Please update your cart.")
        return redirect('cart:cartview')

    form = {}
    if request.method == "POST":
        form = {k: request.POST.get(k, '').strip() for k in ('ph', 'a', 'pin', 'lm')}
        errors = _validate_address(form)
        if errors:
            for e in errors:
                messages.error(request, e)
            return render(request, 'placeorder.html', {'form': form})

        total = int(sum(i.subtotal() for i in cart) * 100)  # in paise
        try:
            response_payment = razorpay_client().order.create(dict(amount=total, currency='INR'))
        except Exception:
            messages.error(request, "We couldn't reach the payment service. Please try again in a moment.")
            return render(request, 'placeorder.html', {'form': form})
        if response_payment.get('status') != 'created':
            messages.error(request, "The payment could not be started. Please try again.")
            return render(request, 'placeorder.html', {'form': form})

        order_id = response_payment['id']
        with transaction.atomic():
            # Retire this customer's earlier unpaid checkout attempts, so going back
            # and pressing Continue again doesn't pile up duplicate orders. They are
            # kept (not deleted) in case one of them was actually paid and Razorpay's
            # confirmation is still on its way; it will then be marked paid.
            Order.objects.filter(user=u, payment_status="pending").update(payment_status="superseded")

            Payment.objects.create(name=u.username, amount=total, order_id=order_id)
            for i in cart:
                Order.objects.create(user=u, product=i.product, no_of_items=i.quantity,
                                     unit_price=i.product.price, phone=int(form['ph']),
                                     address=form['a'], pincode=int(form['pin']), landmark=form['lm'],
                                     order_id=order_id)
        response_payment['name'] = u.username
        return render(request, "payment.html", {"payment": response_payment,
                                                "amount_rupees": sum(i.subtotal() for i in cart),
                                                "razorpay_key_id": settings.RAZORPAY_KEY_ID})
    return render(request, 'placeorder.html', {'form': form})


@csrf_exempt  # Razorpay posts here; the payment signature below is what proves the request is genuine.
def payment_status(request):
    if request.method != "POST":
        return redirect('shop:category')
    response = request.POST
    try:
        param_dict = {
            "razorpay_order_id": response["razorpay_order_id"],
            "razorpay_payment_id": response["razorpay_payment_id"],
            "razorpay_signature": response["razorpay_signature"]
        }
        razorpay_client().utility.verify_payment_signature(param_dict)
    except (KeyError, razorpay.errors.SignatureVerificationError):
        return render(request, "status.html", {'status': False})

    # The signature is valid, so this order really was paid. Find whose order it is
    # from our own records, never from anything in the URL.
    ok = mark_order_paid(param_dict["razorpay_order_id"], param_dict["razorpay_payment_id"])
    return render(request, "status.html", {'status': ok})


PAID_EVENTS = {'payment.captured', 'order.paid'}


@csrf_exempt
@require_POST
def razorpay_webhook(request):
    """Razorpay calls this server-to-server when a payment completes, so orders are
    confirmed even if the customer closes the tab before returning to the site."""
    secret = settings.RAZORPAY_WEBHOOK_SECRET
    signature = request.headers.get('X-Razorpay-Signature', '')
    if not secret:
        log.error("Razorpay webhook received but RAZORPAY_WEBHOOK_SECRET is not set")
        return HttpResponse(status=503)
    body = request.body.decode('utf-8')
    try:
        razorpay_client().utility.verify_webhook_signature(body, signature, secret)
        event = json.loads(body)
    except (razorpay.errors.SignatureVerificationError, ValueError):
        return HttpResponseBadRequest("invalid signature")

    if event.get('event') in PAID_EVENTS:
        entity = event.get('payload', {}).get('payment', {}).get('entity', {})
        order_id, payment_id = entity.get('order_id'), entity.get('id')
        if order_id and payment_id:
            mark_order_paid(order_id, payment_id, amount=entity.get('amount'))
    # Always 200 for genuine calls, so Razorpay doesn't keep retrying events we don't use.
    return HttpResponse("ok")


@login_required
def order_view(request):
    o = Order.objects.filter(user=request.user, payment_status="paid").select_related('product').order_by('-ordered_date')
    return render(request, "orders.html", {"orders": o})
