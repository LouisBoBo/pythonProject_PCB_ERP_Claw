"""
Agent 加载器

使用单例模式加载和管理 DeepAgent 实例。
Agent 实例通过 agent.main_agent.get_agent_async() 懒加载，
内部已集成 MongoDBSaver checkpointer 实现对话状态持久化。
"""

import sys
from pathlib import Path
from typing import Optional, List, Dict, Any
import uuid
from datetime import datetime

# 将项目根目录添加到 Python 路径
PROJECT_DIR = Path(__file__).parent.parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from pymongo import MongoClient

# 导入配置
from agent.settings import settings
from api_view import local_session_store as local_store
from api_view.web_config import (
    MONGODB_URI,
    MONGODB_DB_NAME,
    MONGODB_CHECKPOINT_COLLECTION,
)

_SESSION_OWNERS = "session_owners"


# 全局单例实例旁的进程内归属表（Mongo 无鉴时兜底）
_memory_owners: Dict[str, str] = {}
_memory_titles: Dict[str, str] = {}


class AgentLoader:
    """
    Agent 加载器单例类

    负责管理 Agent 生命周期、MongoDB 连接和会话相关操作。
    Agent 实例通过 main_agent.get_agent_async() 懒加载，
    checkpointer 由 main_agent 内部统一管理（MongoDBSaver）。
    """

    # 类级别的单例实例
    _instance: Optional['AgentLoader'] = None
    # MongoDB 客户端（用于展示消息存取、会话管理等直接 DB 操作）
    _mongodb_client: Optional[MongoClient] = None
    # 是否已初始化
    _initialized: bool = False
    # Agent 实例
    _agent = None

    def __new__(cls):
        """确保单例模式"""
        if cls._instance is None:
            cls._instance = super().__new__(cls)
        return cls._instance

    async def initialize(self):
        """
        初始化 MongoDB 客户端并懒加载 Agent 实例。

        Agent 通过 main_agent.get_agent_async() 获取，
        内部已集成 MongoDBSaver checkpointer，无需在此重复创建。

        Returns:
            Agent 实例
        """
        if self._initialized and self._agent is not None:
            return self._agent

        print("[AgentLoader] 开始初始化...")

        try:
            # 创建 MongoDB 客户端（用于展示消息存取、会话管理等直接 DB 操作）
            self._mongodb_client = MongoClient(MONGODB_URI)

            # 通过 main_agent 的懒加载方法获取 Agent（内部已集成 MongoDBSaver checkpointer）
            from agent.main_agent import get_agent_async
            self._agent = await get_agent_async()

            self._initialized = True
            print("[AgentLoader] 初始化完成")
        except Exception:
            # Agent 创建失败时清理 MongoClient，防止重试时连接泄漏
            if self._mongodb_client is not None:
                self._mongodb_client.close()
                self._mongodb_client = None
            raise

        return self._agent

    @property
    def agent(self):
        """
        获取 Agent 实例

        Returns:
            Agent 实例

        Raises:
            RuntimeError: 如果 Agent 未初始化
        """
        if self._agent is None:
            raise RuntimeError("Agent 未初始化，请先调用 initialize() 方法")
        return self._agent

    # checkpointer 已由 main_agent 内部通过 MongoDBSaver 统一管理，
    # 不再在 AgentLoader 中重复创建。Agent 的 astream/aget_state 等
    # 方法直接使用其内部 checkpointer 进行对话状态持久化。

    def create_config(
        self,
        thread_id: Optional[str] = None,
        user_id: Optional[str] = None,
        **kwargs
    ) -> Dict[str, Any]:
        """
        创建 Agent 调用配置

        Args:
            thread_id: 会话 ID，为空则自动生成
            user_id: 用户 ID，用于记忆隔离和上下文注入。
                     为空时使用 'default_user'，多用户场景必须传入。
            **kwargs: 其他可配置的参数

        Returns:
            Dict: Agent 配置字典
        """
        return {
            "configurable": {
                "thread_id": thread_id or str(uuid.uuid4()),
                "user_id": user_id or settings.default_user_id,
                **kwargs
            }
        }

    def _owners_collection(self):
        if self._mongodb_client is None:
            return None
        return self._mongodb_client[MONGODB_DB_NAME][_SESSION_OWNERS]

    def bind_session_owner(self, thread_id: str, user_id: str) -> None:
        """绑定会话归属用户（幂等；首次写入生效）。Mongo 失败时写入本地/内存表。"""
        if not thread_id or not user_id:
            return
        if thread_id not in _memory_owners:
            _memory_owners[thread_id] = user_id
        local_store.bind_owner(thread_id, user_id)

        col = self._owners_collection()
        if col is None:
            return
        try:
            col.create_index("thread_id", unique=True)
            col.create_index("user_id")
        except Exception:
            pass
        try:
            existing = col.find_one({"thread_id": thread_id})
            if existing:
                return
            col.insert_one(
                {
                    "thread_id": thread_id,
                    "user_id": user_id,
                    "created_at": datetime.now(),
                }
            )
        except Exception as e:
            print(f"[AgentLoader] 绑定会话归属失败(已用本地兜底): {e}")

    def get_session_owner(self, thread_id: str) -> Optional[str]:
        if thread_id in _memory_owners:
            return _memory_owners[thread_id]
        local_owner = local_store.get_owner(thread_id)
        if local_owner:
            _memory_owners[thread_id] = local_owner
            return local_owner
        col = self._owners_collection()
        if col is None:
            return None
        try:
            doc = col.find_one({"thread_id": thread_id})
            if doc and doc.get("user_id"):
                _memory_owners[thread_id] = doc["user_id"]
                if doc.get("title"):
                    _memory_titles[thread_id] = doc["title"]
                return doc["user_id"]
            return None
        except Exception:
            return None

    def get_session_title(self, thread_id: str) -> Optional[str]:
        """读取会话自定义标题（内存 → 本地 → Mongo）。"""
        if thread_id in _memory_titles:
            return _memory_titles[thread_id]
        local_title = local_store.get_title(thread_id)
        if local_title:
            _memory_titles[thread_id] = local_title
            return local_title
        col = self._owners_collection()
        if col is None:
            return None
        try:
            doc = col.find_one({"thread_id": thread_id}, {"title": 1})
            title = (doc or {}).get("title")
            if title:
                _memory_titles[thread_id] = title
                return title
        except Exception:
            return None
        return None

    def set_session_title(self, thread_id: str, title: str) -> bool:
        """持久化会话标题；Mongo 失败时仍写入本地/内存。"""
        title = (title or "").strip()
        if not thread_id or not title:
            return False
        _memory_titles[thread_id] = title
        local_store.set_title(thread_id, title)
        col = self._owners_collection()
        if col is None:
            return True
        try:
            col.update_one(
                {"thread_id": thread_id},
                {
                    "$set": {"title": title, "title_updated_at": datetime.now()},
                    "$setOnInsert": {
                        "user_id": _memory_owners.get(thread_id) or settings.default_user_id,
                        "created_at": datetime.now(),
                    },
                },
                upsert=True,
            )
            return True
        except Exception as e:
            print(f"[AgentLoader] 更新会话标题失败(已用本地兜底): {e}")
            return True

    def get_thread_ids_for_user(self, user_id: str) -> List[str]:
        """按用户过滤会话；合并 Mongo / 本地 / 内存归属。"""
        mem = [tid for tid, uid in _memory_owners.items() if uid == user_id]
        local_ids = local_store.thread_ids_for_user(user_id)
        col = self._owners_collection()
        owned: List[str] = []
        if col is not None:
            try:
                owned = [
                    d["thread_id"]
                    for d in col.find({"user_id": user_id}, {"thread_id": 1})
                    if d.get("thread_id")
                ]
                if not owned and col.count_documents({}) == 0:
                    if user_id == settings.default_user_id:
                        owned = self.get_all_thread_ids()
            except Exception as e:
                print(f"[AgentLoader] 按用户取会话失败(用本地/内存): {e}")
        return list(dict.fromkeys(owned + local_ids + mem))

    def thread_exists(self, thread_id: str) -> bool:
        if not thread_id:
            return False
        if local_store.thread_exists(thread_id):
            return True
        if self._mongodb_client is None:
            return False
        db = self._mongodb_client[MONGODB_DB_NAME]
        try:
            if db[MONGODB_CHECKPOINT_COLLECTION].find_one({"thread_id": thread_id}):
                return True
            if db["session_display_messages"].find_one({"thread_id": thread_id}):
                return True
        except Exception:
            return False
        return False

    def assert_session_owner(self, thread_id: str, user_id: str) -> bool:
        """
        校验会话是否属于该用户。
        - 已有归属：必须匹配
        - 无归属且已有数据：仅默认用户可认领（迁移）
        - 无归属且无数据：视为新建，当前用户绑定
        """
        owner = self.get_session_owner(thread_id)
        if owner is None:
            if self.thread_exists(thread_id):
                if user_id == settings.default_user_id:
                    self.bind_session_owner(thread_id, user_id)
                    return True
                return False
            self.bind_session_owner(thread_id, user_id)
            return True
        return owner == user_id

    async def get_state_history(
        self,
        thread_id: str,
        limit: int = 50
    ) -> List[Any]:
        """
        获取会话的历史状态

        Args:
            thread_id: 会话 ID
            limit: 返回的最大状态数量

        Returns:
            List[StateSnapshot]: 状态快照列表
        """
        config = self.create_config(thread_id)
        states = []

        # 使用 agent.get_state_history 获取历史
        async for state in self.agent.aget_state_history(config):
            states.append(state)
            if len(states) >= limit:
                break

        return states

    async def get_current_messages(self, thread_id: str) -> List[Dict[str, Any]]:
        """
        获取当前会话的消息列表

        Args:
            thread_id: 会话 ID

        Returns:
            List[Dict]: 消息列表
        """
        config = self.create_config(thread_id)

        try:
            state = await self.agent.aget_state(config)
            if state and state.values:
                return state.values.get("messages", [])
        except Exception as e:
            print(f"[AgentLoader] 获取消息失败: {e}")

        return []

    def get_all_thread_ids(self) -> List[str]:
        """
        从 MongoDB 获取所有会话的 thread_id

        Returns:
            List[str]: 所有会话 ID 列表
        """
        if self._mongodb_client is None:
            return []

        db = self._mongodb_client[MONGODB_DB_NAME]
        collection = db[MONGODB_CHECKPOINT_COLLECTION]

        # 获取所有唯一的 thread_id（MongoDB 文档中 thread_id 直接存储在顶层字段）
        thread_ids = collection.distinct("thread_id")

        # 过滤掉空值和通配符
        return [tid for tid in thread_ids if tid and tid != "*" and tid != "" and tid is not None]

    def get_session_updated_at(self, thread_id: str) -> datetime:
        """
        获取会话的最后更新时间

        Args:
            thread_id: 会话 ID

        Returns:
            datetime: 最后更新时间
        """
        # 本地 meta 优先（Mongo 不可用时的可靠来源）
        local_ts = local_store.get_updated_at(thread_id)

        if self._mongodb_client is None:
            return local_ts

        db = self._mongodb_client[MONGODB_DB_NAME]
        collection = db[MONGODB_CHECKPOINT_COLLECTION]

        try:
            latest_doc = collection.find_one(
                {"thread_id": thread_id},
                sort=[("_id", -1)]
            )

            if latest_doc:
                if "_id" in latest_doc and hasattr(latest_doc["_id"], 'generation_time'):
                    return latest_doc["_id"].generation_time
                elif "_id" in latest_doc:
                    import bson
                    if isinstance(latest_doc["_id"], bson.objectid.ObjectId):
                        return latest_doc["_id"].generation_time

            return local_ts
        except Exception as e:
            print(f"[AgentLoader] 获取会话时间失败: {e}")
            return local_ts

    async def delete_session(self, thread_id: str) -> bool:
        """
        删除会话（checkpoint + 展示消息 + 归属）
        """
        local_ok = local_store.delete_session(thread_id)
        _memory_owners.pop(thread_id, None)
        _memory_titles.pop(thread_id, None)

        if self._mongodb_client is None:
            return local_ok

        db = self._mongodb_client[MONGODB_DB_NAME]
        collection = db[MONGODB_CHECKPOINT_COLLECTION]

        try:
            result = collection.delete_many({
                "thread_id": thread_id
            })
            display_collection = db["session_display_messages"]
            display_result = display_collection.delete_many({"thread_id": thread_id})
            owners_result = db[_SESSION_OWNERS].delete_many({"thread_id": thread_id})
            print(
                f"[AgentLoader] 已删除会话 {thread_id}，"
                f"checkpoint {result.deleted_count} 条，"
                f"展示消息 {display_result.deleted_count} 条，"
                f"归属 {owners_result.deleted_count} 条"
            )
            return True
        except Exception as e:
            print(f"[AgentLoader] 删除会话失败: {e}")
            return local_ok


    # ============================================================
    # 完整展示消息存取（包含子代理消息，解决 checkpoint 丢失子代理消息的问题）
    # ============================================================

    # 单字段最大字符数（约 500KB），防止单条消息超过 MongoDB 16MB 文档限制
    _MAX_FIELD_LENGTH = 500_000

    @classmethod
    def _truncate_message_fields(cls, msg: Dict[str, Any]) -> Dict[str, Any]:
        """截断消息中的超长文本字段，避免单文档超过 MongoDB 16MB 限制"""
        for field in ("text", "content", "args"):
            if field in msg and isinstance(msg[field], str) and len(msg[field]) > cls._MAX_FIELD_LENGTH:
                msg[field] = msg[field][:cls._MAX_FIELD_LENGTH] + "\n\n...(内容过长已截断)"
        return msg

    async def save_display_messages(self, thread_id: str, messages: List[Dict[str, Any]]) -> bool:
        """
        将完整的展示消息逐条存入 MongoDB，并始终写入本地兜底。
        """
        safe_messages = [self._truncate_message_fields(dict(m)) for m in messages]
        local_ok = local_store.save_messages(thread_id, safe_messages)

        if self._mongodb_client is None:
            return local_ok

        try:
            db = self._mongodb_client[MONGODB_DB_NAME]
            collection = db["session_display_messages"]

            try:
                collection.create_index([("thread_id", 1), ("index", 1)])
            except Exception:
                pass

            collection.delete_many({"thread_id": thread_id})

            if safe_messages:
                now = datetime.now()
                docs = []
                for i, msg in enumerate(safe_messages):
                    docs.append({
                        "thread_id": thread_id,
                        "index": i,
                        "message": msg,
                        "updated_at": now
                    })
                collection.insert_many(docs)
                print(f"[AgentLoader] 已保存 {len(docs)} 条展示消息，thread_id={thread_id}")

            return True
        except Exception as e:
            print(f"[AgentLoader] 保存展示消息失败(已用本地兜底): {e}")
            import traceback
            traceback.print_exc()
            return local_ok

    async def get_display_messages(self, thread_id: str) -> Optional[List[Dict[str, Any]]]:
        """
        优先 Mongo，失败或为空时读本地展示消息。
        """
        if self._mongodb_client is not None:
            try:
                db = self._mongodb_client[MONGODB_DB_NAME]
                collection = db["session_display_messages"]

                cursor = collection.find({"thread_id": thread_id}).sort("index", 1)
                docs = list(cursor)

                if docs:
                    messages = [doc["message"] for doc in docs]
                    print(f"[AgentLoader] 已读取 {len(messages)} 条展示消息，thread_id={thread_id}")
                    return messages
            except Exception as e:
                print(f"[AgentLoader] 读取展示消息失败(尝试本地): {e}")

        return local_store.load_messages(thread_id)

# 全局单例实例
agent_loader = AgentLoader()
