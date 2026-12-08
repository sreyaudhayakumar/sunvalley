# Todo_crop_plan/urls.py

from django.urls import path
from .views import *

urlpatterns = [
    path("todos/", CropPlanTodoListView.as_view(), name="todo-list"),
    path("todos/<int:id>/", CropPlanTodoCompleteView.as_view(), name="todo-complete"),
    path("todos/by-date/", CropPlanTodoByDateView.as_view(), name="todo-by-date"),
]