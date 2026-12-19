"""
URL configuration for ecommerce project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path
from django.views.generic import TemplateView
from shop import views
app_name='shop'


def page(template):
    return TemplateView.as_view(template_name=f'policies/{template}.html')


urlpatterns = [
    path('',views.category,name='category'),
    path('product/<int:i>',views.product,name='product'),
    path('productdetails/<int:i>',views.productdetails,name='productdetails'),
    path('register',views.register,name="register"),
    path('userlogin',views.user_login,name='userlogin'),
    path('userlogout',views.user_logout,name='userlogout'),
    path('terms',page('terms'),name='terms'),
    path('privacy',page('privacy'),name='privacy'),
    path('refund-policy',page('refunds'),name='refunds'),
    path('shipping-policy',page('shipping'),name='shipping'),
    path('contact',page('contact'),name='contact'),
]
