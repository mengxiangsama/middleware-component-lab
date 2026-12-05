import com.google.protobuf.DescriptorProtos.*;
import com.google.protobuf.Descriptors.*;
import com.google.protobuf.DynamicMessage;
import com.google.protobuf.InvalidProtocolBufferException;
import com.google.protobuf.util.JsonFormat;

class Verify {
    static FieldDescriptorProto field(String name,int n) {
        return FieldDescriptorProto.newBuilder().setName(name).setNumber(n)
            .setType(FieldDescriptorProto.Type.TYPE_STRING).build();
    }
    static Descriptor schema(boolean newVersion) throws DescriptorValidationException {
        DescriptorProto.Builder message=DescriptorProto.newBuilder().setName("Shipment");
        message.addField(field("shipment_id",1));
        if(newVersion) message.addField(field("hold_reason",2));
        var file=FileDescriptorProto.newBuilder().setName("shipment.proto")
            .setPackage("lab.shipment").setSyntax("proto3").addMessageType(message).build();
        return FileDescriptor.buildFrom(file,new FileDescriptor[0]).findMessageTypeByName("Shipment");
    }
    static void equals(Object actual,Object wanted) {
        if(!java.util.Objects.equals(actual,wanted))
            throw new AssertionError("expected "+wanted+", got "+actual);
    }
    static Object at(DynamicMessage row,int field) {
        return row.getField(row.getDescriptorForType().findFieldByNumber(field));
    }
    public static void main(String[] args) throws Exception {
        var old=schema(false);
        var current=schema(true);
        var message=DynamicMessage.newBuilder(current)
            .setField(current.findFieldByNumber(1),"000123-1")
            .setField(current.findFieldByNumber(2),"CUSTOMS")
            .build();
        var oldBinary=DynamicMessage.parseFrom(old,message.toByteArray());
        equals(oldBinary.getUnknownFields().asMap().keySet(),java.util.Set.of(2));
        var recovered=DynamicMessage.parseFrom(current,oldBinary.toByteArray());
        equals(at(recovered,1),"000123-1");
        equals(at(recovered,2),"CUSTOMS");

        var json=JsonFormat.printer().print(message);
        try {
            JsonFormat.parser().merge(json,DynamicMessage.newBuilder(old));
            throw new AssertionError("old default JSON parser accepted an unknown name");
        } catch(InvalidProtocolBufferException expected) {}
        var permissive=DynamicMessage.newBuilder(old);
        JsonFormat.parser().ignoringUnknownFields().merge(json,permissive);
        var afterJson=DynamicMessage.parseFrom(current,permissive.build().toByteArray());
        equals(at(afterJson,1),"000123-1");
        equals(at(afterJson,2),"");

        var bridged=DynamicMessage.newBuilder(current);
        JsonFormat.parser().merge(JsonFormat.printer().print(oldBinary),bridged);
        equals(at(bridged.build(),2),"");
        System.out.println("old binary parse/re-encode preserves unknown tag 2, new reader sees CUSTOMS");
        System.out.println("old ProtoJSON rejects or discards that field; old binary-to-JSON also drops it");
    }
}
