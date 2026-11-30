package io.github.middlewarelab.mybatistenant;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

@TableName("tenant_orders")
public class TenantOrder {
    @TableId(type = IdType.ASSIGN_ID)
    private Long id;
    private String description;

    public TenantOrder() {
    }

    public TenantOrder(String description) {
        this.description = description;
    }

    public Long getId() {
        return id;
    }

    public void setId(Long id) {
        this.id = id;
    }

    public String getDescription() {
        return description;
    }

    public void setDescription(String description) {
        this.description = description;
    }
}
