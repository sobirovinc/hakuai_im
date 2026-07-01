from django.urls import path

from . import views

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('medicines/', views.medicine_list, name='medicine_list'),
    path('medicines/add/', views.medicine_create, name='medicine_create'),
    path('medicines/autocomplete/', views.medicine_autocomplete, name='medicine_autocomplete'),
    path('medicines/<int:pk>/', views.medicine_detail, name='medicine_detail'),
    path('medicines/<int:pk>/edit/', views.medicine_update, name='medicine_update'),
    path('medicines/<int:pk>/receive/', views.receive_stock, name='receive_stock'),
    path('barcode/lookup/', views.barcode_lookup, name='barcode_lookup'),
    path('history/', views.history, name='history'),
    path('mode/set/', views.set_workflow_mode, name='set_workflow_mode'),
    path('telegram/webhook/', views.telegram_webhook, name='telegram_webhook'),
    path('prescription/cart/start/', views.cart_start, name='cart_start'),
    path('prescription/cart/cancel/', views.cart_cancel, name='cart_cancel'),
    path('prescription/cart/add/', views.cart_add, name='cart_add'),
    path('prescription/cart/update/', views.cart_update, name='cart_update'),
    path('prescription/cart/remove/', views.cart_remove, name='cart_remove'),
    path('prescription/cart/details/', views.cart_details, name='cart_details'),
    path('prescription/cart/checkout/', views.cart_checkout, name='cart_checkout'),
    path('patients/autocomplete/', views.patient_autocomplete, name='patient_autocomplete'),
    path('patients/<str:patient_id>/history/', views.patient_history_api, name='patient_history_api'),
]
