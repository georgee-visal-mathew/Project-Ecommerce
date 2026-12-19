from django.shortcuts import render
from django.db.models import Q
from shop.models import Product

def search_products(request):
    product=None
    query=""
    if(request.method=="POST"):
        query=request.POST.get("q","").strip()
        if query:
            product=Product.objects.filter(Q(name__icontains=query),available=True)
    return render(request,"searchres.html",{'product':product,'query':query})