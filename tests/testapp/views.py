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


# --- multipart / file uploads (the clients' bracket encoding) -------------

from django.views.generic import FormView  # noqa: E402


class UploadForm(forms.Form):
    name = forms.CharField()
    avatar = forms.FileField()
    agree = forms.BooleanField()
    tags = forms.MultipleChoiceField(choices=[("a", "a"), ("b", "b"), ("c", "c")], required=False)

    def clean_avatar(self):
        avatar = self.cleaned_data["avatar"]
        if avatar.size > 10:
            raise forms.ValidationError("Avatar too large.")
        return avatar


class UploadView(PrecognitionFormMixin, FormView):
    form_class = UploadForm
    template_name = "testapp/post_form.html"
    success_url = "/done/"


class UploadSerializer(serializers.Serializer):
    name = serializers.CharField()
    avatar = serializers.FileField()
    agree = serializers.BooleanField()
    address = AddressSerializer()
    tags = serializers.ListField(child=serializers.CharField(max_length=5))
    docs = serializers.ListField(child=serializers.FileField(), required=False)


class UploadAPIView(PrecognitionMixin, APIView):
    precognition_serializer_class = UploadSerializer

    def post(self, request):
        serializer = UploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        SIDE_EFFECTS.append("upload")
        return Response({
            "city": data["address"]["city"],
            "tags": data["tags"],
            "agree": data["agree"],
            "avatar": data["avatar"].name,
            "docs": [d.name for d in data.get("docs", [])],
        }, status=201)


# --- formsets --------------------------------------------------------------

from django_precognition import combine, formset_data, request_data  # noqa: E402


class OrderForm(forms.Form):
    customer = forms.CharField()


class ItemForm(forms.Form):
    name = forms.CharField()
    qty = forms.IntegerField(max_value=10)


ItemFormSet = forms.formset_factory(ItemForm, extra=0, min_num=1, validate_min=True)


def item_formset(request):
    items = request_data(request).get("items", [])
    return ItemFormSet(formset_data(items, "items"), prefix="items")


class OrderView(PrecognitionFormMixin, FormView):
    form_class = OrderForm
    template_name = "testapp/post_form.html"
    success_url = "/done/"

    def get_precognition_formsets(self, form):
        return {"items": item_formset(self.request)}

    def form_valid(self, form):
        SIDE_EFFECTS.append("order")
        return super().form_valid(form)


@precognitive
def order_fbv(request):
    form = OrderForm(request_data(request))
    if response := precognition_response(request, combine(form, items=item_formset(request))):
        return response
    SIDE_EFFECTS.append("order_fbv")
    return HttpResponse(status=201)
