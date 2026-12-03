package io.github.middlewarelab.mybatisbatch;

import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

@TableName("warehouse_stock")
public record StockRow(@TableId(type = IdType.INPUT) Long id, String sku, int quantity) { }
