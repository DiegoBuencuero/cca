from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path
from django.views.generic import TemplateView

from monitoreo.views import ajax_estadisticas, ajax_estado_receptor, ajax_probar_conexion, ajax_serie

urlpatterns = [
    path('admin/', admin.site.urls),

    # Login
    path('login/', auth_views.LoginView.as_view(template_name='login.html', redirect_authenticated_user=True), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('cuentas/', include('allauth.socialaccount.providers.microsoft.urls')),
    path('cuentas/', include('allauth.socialaccount.urls')),

    path('', TemplateView.as_view(template_name='index.html'), name='inicio'),
    path('index5/', TemplateView.as_view(template_name='index5.html'), name='index5'),

    path('ajax/estado/', ajax_estado_receptor, name='ajax_estado_receptor'),
    path('ajax/estadisticas/', ajax_estadisticas, name='ajax_estadisticas'),
    path('ajax/serie/', ajax_serie, name='ajax_serie'),
    path('ajax/probar/', ajax_probar_conexion, name='ajax_probar_conexion'),
]