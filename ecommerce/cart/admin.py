import csv

from django.contrib import admin, messages
from django.http import HttpResponse
from django.template.response import TemplateResponse
from django.utils import timezone
from django.utils.html import format_html

from cart.fulfilment import STATUS_LABELS, update_delivery_status
from cart.models import Cart, Payment, Order

STATUS_COLOURS = {
    'pending': '#b26a00',
    'shipped': '#0b5ed7',
    'out_for_delivery': '#6f42c1',
    'delivered': '#198754',
    'cancelled': '#6c757d',
}


class PaymentFilter(admin.SimpleListFilter):
    """Shows paid orders unless asked otherwise; abandoned checkouts are just noise."""
    title = 'payment'
    parameter_name = 'payment'

    def lookups(self, request, model_admin):
        return [*Order.PAYMENT_STATUSES, ('all', 'All')]

    def queryset(self, request, queryset):
        value = self.value() or 'paid'
        return queryset if value == 'all' else queryset.filter(payment_status=value)

    def choices(self, changelist):
        current = self.value() or 'paid'
        for lookup, title in self.lookup_choices:
            yield {'selected': current == lookup,
                   'query_string': changelist.get_query_string({self.parameter_name: lookup}),
                   'display': title}


class DeliveryFilter(admin.SimpleListFilter):
    title = 'delivery'
    parameter_name = 'delivery'

    def lookups(self, request, model_admin):
        return [('open', 'Not delivered yet'), *Order.DELIVERY_STATUSES]

    def queryset(self, request, queryset):
        value = self.value()
        if value == 'open':
            return queryset.filter(delivery_status__in=['pending', 'shipped', 'out_for_delivery'])
        if value:
            return queryset.filter(delivery_status=value)
        return queryset


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ('order_ref', 'ordered_date', 'customer', 'product', 'no_of_items', 'total_display',
                    'payment_status', 'delivery_badge', 'phone', 'pincode')
    list_display_links = ('order_ref', 'product')
    list_filter = (PaymentFilter, DeliveryFilter, 'ordered_date')
    search_fields = ('order_id', 'user__username', 'user__email', 'user__first_name', 'user__last_name',
                     'phone', 'pincode', 'product__name', 'tracking_info')
    date_hierarchy = 'ordered_date'
    ordering = ('-ordered_date',)
    list_select_related = ('user', 'product')
    list_per_page = 50
    actions = ['mark_shipped', 'mark_out_for_delivery', 'mark_delivered', 'mark_cancelled', 'export_csv']

    readonly_fields = ('order_id', 'ordered_date', 'customer_details', 'product', 'no_of_items', 'unit_price',
                       'total_display', 'payment_status', 'status_updated')
    fieldsets = (
        ('Order', {'fields': ('order_id', 'ordered_date', 'payment_status', 'customer_details')}),
        ('Item', {'fields': ('product', 'no_of_items', 'unit_price', 'total_display')}),
        ('Delivery', {
            'fields': ('delivery_status', 'tracking_info', 'status_updated'),
            'description': 'Changing the status emails the customer (except "To ship"). '
                           'Cancelling puts the items back in stock; refund the payment in the Razorpay Dashboard.',
        }),
        ('Ship to', {'fields': ('phone', 'address', 'pincode', 'landmark')}),
    )

    # --- list columns ---

    @admin.display(description='Order', ordering='order_id')
    def order_ref(self, obj):
        return obj.order_id or '—'

    @admin.display(description='Customer', ordering='user__username')
    def customer(self, obj):
        return obj.user.get_full_name() or obj.user.username

    @admin.display(description='Customer')
    def customer_details(self, obj):
        u = obj.user
        return format_html('{} ({})<br>{}', u.get_full_name() or u.username, u.username, u.email or 'no email')

    @admin.display(description='Total')
    def total_display(self, obj):
        return f"₹{obj.total():,.2f}"

    @admin.display(description='Delivery', ordering='delivery_status')
    def delivery_badge(self, obj):
        return format_html('<strong style="color:{}">{}</strong>',
                           STATUS_COLOURS.get(obj.delivery_status, '#000'), obj.get_delivery_status_display())

    # --- orders come from checkout, never typed in by hand ---

    def has_add_permission(self, request):
        return False

    # --- editing one order ---

    def save_model(self, request, obj, form, change):
        if not change:
            return super().save_model(request, obj, form, change)
        old = Order.objects.get(pk=obj.pk)
        new_status, new_tracking = obj.delivery_status, obj.tracking_info
        obj.delivery_status, obj.tracking_info = old.delivery_status, old.tracking_info
        super().save_model(request, obj, form, change)  # saves address edits
        if new_status != old.delivery_status or new_tracking != old.tracking_info:
            changed, skipped = update_delivery_status([obj], new_status, tracking_info=new_tracking)
            if skipped:
                self.message_user(request, "This order isn't paid, so its delivery status wasn't changed.",
                                  messages.WARNING)
            elif changed:
                self.message_user(request, f"Status set to \"{STATUS_LABELS[new_status]}\"; the customer has been emailed.")
        obj.refresh_from_db()

    # --- bulk actions ---

    def _set_status(self, request, queryset, status):
        changed, skipped = update_delivery_status(list(queryset), status)
        label = STATUS_LABELS[status]
        if changed:
            self.message_user(request, f"{changed} order item(s) marked \"{label}\". Customers have been emailed.")
        else:
            self.message_user(request, f"No orders changed: they were already \"{label}\".", messages.INFO)
        if skipped:
            self.message_user(request, f"{skipped} unpaid order item(s) skipped.", messages.WARNING)

    @admin.action(description='Mark as shipped (emails customer)')
    def mark_shipped(self, request, queryset):
        self._set_status(request, queryset, 'shipped')

    @admin.action(description='Mark as out for delivery (emails customer)')
    def mark_out_for_delivery(self, request, queryset):
        self._set_status(request, queryset, 'out_for_delivery')

    @admin.action(description='Mark as delivered (emails customer)')
    def mark_delivered(self, request, queryset):
        self._set_status(request, queryset, 'delivered')

    @admin.action(description='Cancel orders (restocks items, emails customer)…')
    def mark_cancelled(self, request, queryset):
        if request.POST.get('confirm') == 'yes':
            self._set_status(request, queryset, 'cancelled')
            return None
        context = {
            **self.admin_site.each_context(request),
            'title': 'Cancel these orders?',
            'orders': queryset.select_related('user', 'product'),
            'action': 'mark_cancelled',
            'action_checkbox_name': admin.helpers.ACTION_CHECKBOX_NAME,
            'opts': self.model._meta,
        }
        return TemplateResponse(request, 'admin/cart/order/confirm_cancel.html', context)

    @admin.action(description='Download selected as CSV (for courier / records)')
    def export_csv(self, request, queryset):
        response = HttpResponse(content_type='text/csv; charset=utf-8')
        stamp = timezone.localtime().strftime('%Y%m%d-%H%M')
        response['Content-Disposition'] = f'attachment; filename="orders-{stamp}.csv"'
        response.write('﻿')  # so Excel opens it as UTF-8
        w = csv.writer(response)
        w.writerow(['Order reference', 'Date', 'Customer', 'Email', 'Phone', 'Address', 'Landmark', 'Pincode',
                    'Product', 'Quantity', 'Price each', 'Total', 'Payment', 'Delivery', 'Tracking'])
        for o in queryset.select_related('user', 'product').order_by('ordered_date'):
            w.writerow([o.order_id, timezone.localtime(o.ordered_date).strftime('%Y-%m-%d %H:%M'),
                        o.user.get_full_name() or o.user.username, o.user.email, o.phone,
                        ' '.join(o.address.split()), o.landmark, o.pincode, o.product.name, o.no_of_items,
                        o.price_each(), o.total(), o.get_payment_status_display(),
                        o.get_delivery_status_display(), o.tracking_info])
        return response


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ('order_id', 'name', 'amount_display', 'paid', 'razorpay_payment_id')
    list_filter = ('paid',)
    search_fields = ('order_id', 'name', 'razorpay_payment_id')
    readonly_fields = ('order_id', 'name', 'amount', 'paid', 'razorpay_payment_id')

    @admin.display(description='Amount', ordering='amount')
    def amount_display(self, obj):
        return f"₹{obj.amount_rupees():,.2f}"

    def has_add_permission(self, request):
        return False


@admin.register(Cart)
class CartAdmin(admin.ModelAdmin):
    list_display = ('user', 'product', 'quantity', 'date_added')
    search_fields = ('user__username', 'product__name')
    list_select_related = ('user', 'product')
    readonly_fields = ('user', 'product', 'quantity', 'date_added')

    def has_add_permission(self, request):
        return False
