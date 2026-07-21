from main import add, divide, Usermanager, Database, get_weather, is_prime, save_user, UserService, APIClient
import pytest



# # item 1
# def test_add():
#     assert add(2,1) == 3, "2 + 1 should be 3"
#     assert add(-1,1) == 0, "-1 + 1 should be 0"
#     assert add(0,0) == 1, "0+0 should be zero"


# # item 2
# def test_divide():
#     with pytest.raises(ValueError, match= "can divide by zero"):
#         assert divide(10,0)


# @pytest.fixture

# def user_manager():
#     ''' CREATES A NEW INSTANCE OF USERMANAGER BEFORE EACH TEST'''
#     return Usermanager()

# user_manager = Usermanager()

# def test_add_user():
#     assert user_manager.add_user("john_doe", "john@example.com") == True
#     assert user_manager.get_user("john_doe") == "john@example.com"


# def test_add_duplicate_user():
#     user_manager.add_user("john_doe", "john@example.com")
#     with pytest.raises(ValueError):
#         user_manager.add_user("john_doe", "another@example.com")



# @pytest.fixture 

# def db():
#     "Provides a fresh instance of the Database class and cleans up after test"
#     database = Database()
#     yield database # provide the fixture instance
#     database.data.clear()

# def test_add_user(db):
#     db.add_user(1,"Alice")
#     assert db.get_user(1) == "Alice"

# def test_add_duplicate_user(db):
#     db.add_user(1,"Alice")
#     with pytest.raises(ValueError, match="User already exists"):
#         db.add_user(1,"Bob")

# def test_delete_user(db):
#     db.add_user(2, "Bob")
#     db.delete_user(2)
#     assert db.get_user(2) is None






# print(is_prime(5))

# @pytest.mark.parametrize("num, expected", [
#     (1,False),
#     (2,True),
#     (3,True),
#     (4,True),
#     (17,True),
#     (18,False),
#     (19,True),
#     (25,False),
# ])

# def test_is_prime(num, expected):
#     assert is_prime(num) == expected


# def test_get_weather(mocker):
#     # mock requests.get
#     mock_get = mocker.patch("main.requests.get")

#     # set return values

#     mock_get.return_value.status_code = 200
#     mock_get.return_value.json.return_value = {"temperature": 25, "condition": "sunny"}

#     # call function

#     result = get_weather("Dubai")

#     # assertions

#     assert result == {"temperature": 25,  "condition": "sunny"}
#     mock_get.assert_called_once_with("https://api.weather.com/v1/Dubai")



# def test_save_user(mocker):
#     mock_conn = mocker.patch("sqlite3.connect")
#     mock_cursor = mock_conn.return_value.cursor.return_value

#     save_user("Alice", 30)

#     mock_conn.assert_called_once_with("users.db")
#     mock_cursor.execute.assert_called_once_with("Insert Into Users (name, age) VALUES (?, ?)", ("Alice", 30))



def test_get_username_with_mock(mocker):
    mock_api_client = mocker.Mock(spec=APIClient)

    mock_api_client.get_user_data.return_value = {"id":  1, "name": "Alice"}

    service = UserService(mock_api_client)
    result = service.get_username(1)

    assert result == "ALICE"
    mock_api_client.get_user_data.assert_called_once_with(1)
