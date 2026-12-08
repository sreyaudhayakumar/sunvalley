"""Third-party API keys."""
from rest_framework import viewsets, status
from rest_framework.permissions import IsAdminUser
from rest_framework.decorators import permission_classes
from rest_framework.response import Response
from farmzone.models import ThirdPartyAPIKey
from farmzone.serializers import ThirdPartyAPIKeySerializer


class ThirdPartyAPIKeyViewSet(viewsets.ModelViewSet):
    """API endpoint for managing third-party API keys."""
    queryset = ThirdPartyAPIKey.objects.all()
    serializer_class = ThirdPartyAPIKeySerializer
    permission_classes = [IsAdminUser]  # Only admin users can manage API keys
    
    def create(self, request, *args, **kwargs):
        """Create a new API key."""
        # Add the API key from the request data
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        serializer.save(api_key=request.data.get('api_key'))
        
        return Response(serializer.data, status=status.HTTP_201_CREATED)
    
    def update(self, request, *args, **kwargs):
        """Update an API key."""
        instance = self.get_object()
        # Update the API key if provided
        if 'api_key' in request.data:
            instance.api_key = request.data.get('api_key')
        
        serializer = self.get_serializer(instance, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        
        return Response(serializer.data)
