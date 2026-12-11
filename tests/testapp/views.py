from django import forms
from django.http import HttpResponse
from django.views.generic import CreateView, UpdateView
from rest_framework import generics, permissions, serializers, viewsets
from rest_framework.response import Response
from rest_framework.views import APIView

from django_precognition import PrecognitionFormMixin, precognition_response, precognitive
from django_precognition.rest_framework import PrecognitionMixin

from .models import Post

SIDE_EFFECTS: list[str] = []


class PostForm(forms.ModelForm):
    class Meta:
        model = Post
        fields = ["title", "body"]

    def clean(self):
        data = super().clean()
        if data.get("title") and data.get("title") == data.get("body"):
            raise forms.ValidationError("Title and body must differ.")
        return data


class PostCreate(PrecognitionFormMixin, CreateView):
    model = Post
    form_class = PostForm
    success_url = "/done/"

    def form_valid(self, form):
        SIDE_EFFECTS.append("form_valid")
        return super().form_valid(form)


class PostUpdate(PrecognitionFormMixin, UpdateView):
    model = Post
    form_class = PostForm
    success_url = "/done/"


@precognitive(form_class=PostForm)
def fbv_create(request):
    SIDE_EFFECTS.append("fbv")
    return HttpResponse("created", status=201)


@precognitive
def explicit_create(request):
    form = PostForm(request.POST)
    if response := precognition_response(request, form):
        return response
    SIDE_EFFECTS.append("explicit")
    return HttpResponse("created", status=201)


def unmarked(request):
    SIDE_EFFECTS.append("unmarked")
    return HttpResponse("ran", status=201)


class AddressSerializer(serializers.Serializer):
    city = serializers.CharField()
    zip = serializers.RegexField(r"^\d{5}$")


class PostSerializer(serializers.ModelSerializer):
    address = AddressSerializer(write_only=True, required=False)
    tags = serializers.ListField(child=serializers.CharField(max_length=5), required=False)

    class Meta:
        model = Post
        fields = ["id", "title", "body", "address", "tags"]

    def create(self, validated_data):
        validated_data.pop("address", None)
        validated_data.pop("tags", None)
        return super().create(validated_data)


class PostViewSet(PrecognitionMixin, viewsets.ModelViewSet):
    queryset = Post.objects.all()
    serializer_class = PostSerializer

    def perform_create(self, serializer):
        SIDE_EFFECTS.append("perform_create")
        serializer.save()


class DenyAll(permissions.BasePermission):
    def has_permission(self, request, view):
        return False


class ProtectedCreate(PrecognitionMixin, generics.CreateAPIView):
    serializer_class = PostSerializer
    permission_classes = [DenyAll]


class PlainAPIView(PrecognitionMixin, APIView):
    precognition_serializer_class = PostSerializer

    def post(self, request):
        SIDE_EFFECTS.append("plain")
        return Response(status=201)


# --- async function views --------------------------------------------------


@precognitive(form_class=PostForm)
async def async_create(request):
    SIDE_EFFECTS.append("async")
    return HttpResponse("created", status=201)


async def _async_get_form(request, pk):
    post = await Post.objects.aget(pk=pk)
    return PostForm(request.POST, instance=post)


@precognitive(get_form=_async_get_form)
async def async_edit(request, pk):
    SIDE_EFFECTS.append("async_edit")
    return HttpResponse("updated")


@precognitive
async def async_explicit(request):
    from django_precognition import aprecognition_response

    form = PostForm(request.POST)
    if response := await aprecognition_response(request, form):
        return response
    SIDE_EFFECTS.append("async_explicit")
    return HttpResponse("created", status=201)


async def async_unmarked(request):
    SIDE_EFFECTS.append("async_unmarked")
    return HttpResponse("ran", status=201)
